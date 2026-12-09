"""Core checks that need no network and no archive."""
import json, subprocess, sys, textwrap
from pathlib import Path

from pse_riman import config
config.ensure_vault()


def test_gate_removes_invented_numbers_and_proof_claims():
    from pse_riman.report.facts import Sheet
    from pse_riman.report import writer as W
    s = Sheet()
    s.add("files", "files", 175187)
    txt = ("[OURS] There are 175,187 files. [OURS] There are 999,999 theorems. "
           "The Riemann Hypothesis is proved. [CLAIM] The author claims to have proved the Riemann Hypothesis.")
    out, rep = W.gate(txt, s)
    assert "175,187" in out and "999,999" not in out
    assert "is proved" not in out and "The author claims" in out
    assert len(rep.removed_numbers) == 1 and len(rep.removed_claims) == 1


def test_scan_counts_a_small_tree(tmp_path):
    from pse_riman.analysis import scan, graph
    src = tmp_path / "lean" / "src"
    (src / "A").mkdir(parents=True)
    (src / "Main.lean").write_text("import A.B\n\ntheorem t : True := trivial\n")
    (src / "A" / "B.lean").write_text(textwrap.dedent("""\
        import Mathlib
        namespace X
        theorem a : 1 = 1 := by sorry
        lemma b : 2 = 2 := rfl
        local instance foo : Inhabited Nat := ⟨0⟩
        def c := 3
        end X
        """))
    db_path = tmp_path / "a.db"
    m = scan.run(tmp_path / "lean", db_path, workers=1)
    db = scan.connect(db_path)
    assert m["files"] == 2
    kinds = dict(db.execute("SELECT kind, count(*) FROM decls GROUP BY kind"))
    assert kinds == {"theorem": 2, "lemma": 1, "instance": 1, "def": 1}
    assert db.execute("SELECT count(*) FROM findings WHERE rule='sorry'").fetchone()[0] == 1
    g = graph.summary(db)
    assert g["in_closure_of_main"] == 2 and g["max_depth"] == 1
    from pse_riman.analysis import published as P
    assert P.ours(db)["defs_toplevel"] == 1          # the local instance is left out


def test_egress_default_deny():
    from pse_riman.guardian.egress import egress, EgressBlocked
    import pytest
    with pytest.raises(EgressBlocked):
        egress().get("https://example.com/")


def test_roles_refuse_same_model():
    from pse_riman.llm import roles as R
    import pytest
    with pytest.raises(ValueError):
        R.set_roles("ollama:x", "ollama:x")


def test_default_roles_are_local_pair(monkeypatch):
    from pse_riman.llm import roles as R, llamaserver as LS
    from pathlib import Path
    assert R.ACER_WRITER.startswith("llamacpp:K2-Horizon")
    assert R.ACER_SKEPTIC.startswith("llamacpp:Inkling-2-Mini")
    assert not R.same_model(R.ACER_WRITER, R.ACER_SKEPTIC)
    be = R.make(R.ACER_SKEPTIC)
    assert isinstance(be, LS.LlamaServerBackend)
    assert LS.profile_for(Path(be.model)).ctx == 8192
    assert LS.profile_for(Path("K2-Horizon-4B-Q5_K_M.gguf")).ctx == 12288
    assert "llama-server" in R.describe(R.ACER_WRITER)


def test_defaults_follow_the_machine(monkeypatch):
    """Each machine keeps the pair measured best on it (2026-11-30); the Writer
    works paragraph by paragraph everywhere."""
    from pse_riman import machine as M
    from pse_riman.llm import roles as R
    from pse_riman.report import writer as W
    monkeypatch.setattr(R, "llama_ok", lambda *a, **k: (True, ""))
    for key, pair, mode in (("acer", (R.ACER_WRITER, R.ACER_SKEPTIC), "paragraph"),
                            ("dell", (R.DELL_WRITER, R.DELL_SKEPTIC), "paragraph")):
        monkeypatch.setattr(M, "profile", lambda refresh=False, k=key: {"acer": M.ACER, "dell": M.DELL}[k])
        assert (R.default_writer_here(), R.default_skeptic_here()) == pair
        assert W.mode_here() == mode


def test_no_local_deepseek_left():
    from pse_riman.llm import roles as R, gguf as G
    assert not any("deepseek" in k.lower() for k in G.PUBLISHED)
    assert "deepseek" not in "".join(w + k for w, k in R.DEFAULTS.values()).lower()


def test_llamaserver_reports_why_an_answer_is_empty(monkeypatch):
    """K2 on 2026-11-30: all tokens went to thinking, the error was empty.
    Now the thinking is measured (never used as text) and the error says so."""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from pse_riman.llm import roles as R, llamaserver as LS
    from pse_riman.llm.backend import Msg

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = json.dumps({"choices": [{"finish_reason": "length", "message": {
                "content": "", "reasoning_content": "x" * 6100}}],
                "usage": {"prompt_tokens": 1644, "completion_tokens": body["max_tokens"]}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(LS, "available", lambda: (True, ""))
        monkeypatch.setattr(LS._Server, "ensure", classmethod(lambda cls, g, on_line=None: srv.server_port))
        r = LS.LlamaServerBackend("/none/K2-Horizon-4B-Q5_K_M.gguf").chat([Msg("user", "x")], max_tokens=1500)
    finally:
        srv.shutdown()
    assert r.text == "" and r.raw["reasoning_chars"] == 6100 and r.stop_reason == "length"
    why = R.empty_reason(r)
    assert "stayed in thinking" in why and "6,100" in why and "limit of 1500" in why


def test_empty_reason_never_blank():
    from pse_riman.llm import roles as R
    from pse_riman.llm.backend import Reply
    assert R.empty_reason(Reply("", "x", "m", 0, 0, "")).strip()
    assert "limit" in R.empty_reason(Reply("", "x", "m", 0, 900, "length"))
    assert "thinking" in R.empty_reason(Reply("<think>a", "x", "m", 0, 900, "length"))


def test_paragraph_token_limit_per_model():
    from pathlib import Path
    from pse_riman.llm import roles as R, llamaserver as LS
    from pse_riman.report import writer as W
    assert LS.para_tokens(R.ACER_WRITER, W.PARA_TOKENS) == 3000
    assert LS.para_tokens(R.ACER_SKEPTIC, W.PARA_TOKENS) == W.PARA_TOKENS == 1500
    assert LS.para_tokens(R.DELL_WRITER, 1500) == 1500
    assert LS.para_tokens("claude:x", 1500) == 1500
    assert "--reasoning-budget" in LS.profile_for(Path("K2-Horizon-4B-Q5_K_M.gguf")).args


def test_concept_places_have_a_stable_order():
    """Two folders with the same count came out in a different order in two runs
    (map table, 2026-11-30): ties are now broken by name."""
    import sqlite3
    from pse_riman.analysis import concepts as CO
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE files (module TEXT, lines INT)")
    db.execute("CREATE TABLE decls (module TEXT, name TEXT, kind TEXT)")
    for m in ("Z.B.WeilBound", "A.C.WeilBound", "M.N.WeilBound"):
        db.execute("INSERT INTO files VALUES (?, 1)", (m,))
    ff = next(c for c in CO.run(db) if c["id"] == "functionfield")
    assert [w for w, _ in ff["where"]] == ["A.C", "M.N", "Z.B"]
