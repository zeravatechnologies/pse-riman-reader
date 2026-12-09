"""Report in two phases (writer for all sections, then skeptic for all), the
skeptic alone on a saved report, and the "→ ∞" guard. No model runs."""
import pytest

from pse_riman import config
config.ensure_vault()


class FakeCall:
    def __init__(self, text="", error="", seconds=1.0):
        self.text, self.error, self.seconds = text, error, seconds


@pytest.fixture
def calls(monkeypatch):
    from pse_riman.llm import roles as R
    log = []

    def fake(agent, spec, system, prompt, **kw):
        log.append(agent)
        return FakeCall("No objections." if agent == "skeptic" else "")
    monkeypatch.setattr(R, "call", fake)
    return log


def _sheet():
    from pse_riman.report.facts import Sheet
    s = Sheet()
    s.add("files", "files", 175187)
    return s


def test_writer_first_for_all_then_skeptic_for_all(calls):
    from pse_riman.report import writer as W
    seen = []
    secs = W.build_report(_sheet(), "local:8080/x", "gguf:y.gguf",
                          on_written=lambda s: seen.append(list(calls)), mode="section")
    n = len(W.SECTIONS)
    assert calls == ["writer"] * n + ["skeptic"] * n
    assert seen == [["writer"] * n]                 # saved before the skeptic started
    assert all(s.skeptic == "No objections." for s in secs)


def test_skeptic_alone_on_a_saved_report(calls):
    from pse_riman.report import writer as W
    sheet = _sheet()
    first = W.write_all(sheet, "", mode="section")                  # templates only, no model
    W.save(first, sheet)
    calls.clear()
    secs = W.skeptic_all(W.load_sections(W.latest_json()), sheet, "gguf:y.gguf")
    assert calls == ["skeptic"] * len(W.SECTIONS)  # the writer is not called again
    assert [s.text for s in secs] == [s.text for s in first]
    assert "No objections." in W.render_markdown(secs, sheet)


def test_skeptic_continues_only_what_is_missing(calls):
    from pse_riman.report import writer as W
    sheet = _sheet()
    secs = W.write_all(sheet, "", mode="section")
    secs[0].skeptic, secs[0].skeptic_by = "A good remark.", "local:8080/x"       # done
    secs[1].skeptic, secs[1].skeptic_by = "(the Skeptic did not answer: pause)", "local:8080/x"
    secs[2].skeptic, secs[2].skeptic_by = "An old remark.", "gguf:other.gguf"   # other model
    calls.clear()
    W.skeptic_all(secs, sheet, "local:8080/x", only_missing=True)
    assert calls == ["skeptic"] * (len(W.SECTIONS) - 1)
    assert secs[0].skeptic == "A good remark."
    assert secs[2].skeptic == "No objections."


def test_rss_creeping_between_calls_is_not_a_runaway():
    from pse_riman.llm import limits as L
    w = L.Watchdog("rss", 12.0)
    assert not any(w.observe(v) for v in (7.00, 7.05, 7.10, 7.15, 7.20, 7.25))
    w = L.Watchdog("rss", 12.0)
    assert [w.observe(v) for v in (7.0, 7.4, 7.8, 8.2)][-1]   # +1.2 GB in 4 steps: real climb
    assert L.Watchdog("rss", 12.0).observe(12.5)               # over L: always


def test_unfinished_think_is_an_error_not_an_answer():
    from pse_riman.llm import roles as R
    assert R._strip_think("<think>thinking for a long time\n\n[stopped: the call timed out]") == ""
    assert R._strip_think("<think>a</think>\n- weakness") == "- weakness"
    assert R._strip_think("ordinary") == "ordinary"


def test_local_roles_get_their_own_time(monkeypatch):
    from pse_riman.llm import roles as R, limits as L
    from pse_riman.llm.backend import Reply
    seen = {}

    class Be:
        lim = L.Limits(call_timeout_s=120.0)

        def chat(self, msgs, **kw):
            seen["timeout"] = self.lim.call_timeout_s
            return Reply("<think>x</think>ok", "gguf", "m", 1, 9, "stop")
    monkeypatch.setattr(R, "make", lambda spec: Be())
    assert R.call("skeptic", "gguf:m", "", "p").text == "ok"
    assert seen["timeout"] == R.ROLE_TIMEOUT_S


def test_speed_counts_only_generation_not_reading():
    from pse_riman.llm import limits as L
    t = [0.0]
    g = L.CallGuard(L.Limits(), clock=lambda: t[0])
    t[0] = 100.0                                    # 100 s reading the prompt
    g.started()                                     # first output token
    t[0] = 110.0
    assert g.finish(57) == pytest.approx(10 / 57)   # not 110 / 57 = 1.93 s/token
    assert not L.paused()


def test_pause_holds_until_the_operator_lifts_it():
    from pse_riman.llm import limits as L
    L.trip("latency", 2.11, 2.0, notify=False)
    with pytest.raises(L.Aborted, match="paused"):
        L.CallGuard(L.Limits()).check()
    L.resume()
    assert not L.paused()
    L.CallGuard(L.Limits()).check()


def test_defaults_are_qwen_writer_and_inkling_skeptic():
    from pse_riman.llm import roles as R
    from pse_riman.llm import gguf as G
    assert R.DELL_WRITER == "gguf:Qwen3.5-9B-Q4_K_M.gguf"
    assert R.DELL_SKEPTIC == "local:8080/inkling"
    assert not R.same_model(R.DELL_WRITER, R.DELL_SKEPTIC)
    assert sorted(G.PUBLISHED) == sorted(["Qwen3.5-9B-Q4_K_M.gguf", "K2-Horizon-4B-Q5_K_M.gguf",
                                          "Inkling-2-Mini-UD-Q2_K_XL.gguf"])   # DeepSeek is gone


def _rich_sheet():
    from pse_riman.report.facts import Sheet
    s = Sheet()
    s.data["compare"] = [
        {"key": "files", "en": "files", "published": 5, "ours": 5, "status": "match", "diff": 0, "why": ""},
        {"key": "defs", "en": "def", "published": 7, "ours": 9, "status": "difference", "diff": 2, "why": "x"}]
    s.data["rules"] = {"kexactB": (120, 40), "kcopy": (7, 4), "addDecl": (2, 1)}
    s.data["topics"] = [("Development.SomeTheory", 90000, 1)]
    return s


def test_compare_says_how_many_differ_not_that_all_match():
    from pse_riman.report import writer as W
    t = W.t_compare(_rich_sheet())
    assert "All" not in t.split("\n")[-2] and "1 differs" in t


def test_conclusion_names_the_own_bypasses_and_the_grh_scope():
    from pse_riman.report import writer as W
    t = W.t_end(_rich_sheet())
    assert "`kexactB` 120 places in 40 files" in t and "`kcopy` 7 places in 4 files" in t
    assert "`addDecl` 2 places in 1 file" in t and "Dirichlet L-functions only" in t


def test_no_unsourced_author_quote():
    from pse_riman.report import writer as W
    t = W.t_bad(_rich_sheet())
    assert "simplif" not in t and "removed" not in t      # no mirror measurement → no claim


def test_facts_export(tmp_path):
    """facts.json carries every fact and exactly the numbers the Gate allows."""
    import json
    sheet = _sheet()
    sheet.add("q", "cited", 8322, "CITED", "https://example.org")
    p = sheet.save_export(tmp_path, "t")
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["format"] == "pse-riman-facts/1"
    assert [f["fid"] for f in d["facts"]] == list(sheet.facts)
    assert d["facts"][1]["tag"] == "CITED" and d["facts"][1]["source"] == "https://example.org"
    assert set(d["numbers"]) == sheet.numbers()
    assert (tmp_path / "facts_latest.json").read_text(encoding="utf-8") == p.read_text(encoding="utf-8")


def test_save_writes_facts_next_to_report(calls):
    from pse_riman.report import writer as W
    sheet = _sheet()
    W.save(W.write_all(sheet, "", mode="section"), sheet)
    assert (config.DIR_REPORTS / "facts_latest.json").exists()
