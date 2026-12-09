"""Accuracy checks around the Writer and the Skeptic. The fixtures reproduce, in
English and with made-up numbers, the kinds of error small local models really
made in tests of 25/26 Nov 2026 (Qwen 3.5 9B and K2-Horizon 3.7B, section 6)."""
from pathlib import Path

import pytest

from pse_riman.report import checks as C

D = Path(__file__).parent / "data"


def _pairs(name):
    t = C.paragraphs((D / "template_bad.txt").read_text())
    n = {C.heading_of(p): p for p in C.paragraphs((D / f"{name}.txt").read_text())}
    return {C.heading_of(p): (p, n.get(C.heading_of(p), "")) for p in t if C.is_prose(p)}


def _why(name, heading):
    t, n = _pairs(name)[heading]
    return " ; ".join(C.check_all(t, n))


def test_template_passes_against_itself():
    for t, _ in _pairs("k2_bad").values():
        assert C.check_all(t, t) == []


def test_qwen_errors_are_caught():
    w = _why("qwen_bad", "No proof to read.")
    assert "Latin" in w and "another language" in w and "new or changed numbers" in w
    w = _why("qwen_bad", "Bypassing the elaborator.")
    assert "number 7 got a new word" in w          # `kcopy` (7) → "in 7 files"
    assert "negations" in w                        # "there are no 0 errors"
    assert "56.6" in _why("qwen_bad", "Disproportionately large areas.")   # files → % of lines
    assert "hedge" in _why("qwen_bad", "Build without a sandbox.")
    assert "Latin" in _why("qwen_bad", "Dependence on Mathlib.")


def test_qwen_invented_paragraph_has_no_place():
    heads = {C.heading_of(p) for p in C.paragraphs((D / "template_bad.txt").read_text())}
    assert "Double check." not in heads             # paragraph by paragraph: it cannot appear


def test_k2_good_paragraphs_pass_and_bad_one_fails():
    w = _why("k2_bad", "No proof to read.")
    assert "linija" in w and "1.75" in w
    for h in ("Bypassing the elaborator.", "Heavy proofs.", "Scope.", "Dependence on Mathlib."):
        assert _why("k2_bad", h) == ""


def test_meaning_preserving_rewrite_passes():
    t = _pairs("k2_bad")["Heavy proofs."][0]
    new = t.replace("The proofs are written for a machine to compute for a long time, not for a "
                    "person to follow.",
                    "The proofs are written so that a machine computes for a long time, not so "
                    "that a person follows them.")
    assert new != t
    assert C.check_all(t, new) == []


@pytest.mark.parametrize("old,new,expect", [
    ("The kernel still checks every declaration", "The kernel confirms every declaration",
     "stronger claim"),
    ("does not by itself make a false proof", "does by itself make a false proof", "negations"),
])
def test_strength(old, new, expect):
    t = _pairs("k2_bad")["Bypassing the elaborator."][0]
    changed = t.replace(old, new)
    assert changed != t
    assert expect in " ".join(C.check_all(t, changed))


def test_skeptic_objections_must_quote_real_text():
    t, n = _pairs("k2_bad")["Heavy proofs."]
    ans = ('OBJECTION | error | "lakefile.toml maxHeartbeats 4,000,000" | not in the facts\n'
           'OBJECTION | overstatement | "The proofs are written for a machine to compute" | too strong\n'
           'OBJECTION | omission | "Lean\'s default is 200,000" | left out\n'
           'OBJECTION | opinion | "The whole project sets maxHeartbeats" | ?')
    o = C.parse_objections(ans, t, n)
    assert [x.valid for x in o] == [False, True, True, False]
    assert "not found" in o[0].reason and o[3].reason == "unknown kind"


def test_report_falls_back_to_template(monkeypatch):
    from pse_riman.llm import roles as R
    from pse_riman.report import writer as W
    from pse_riman.report.facts import Sheet
    tmpl = (D / "template_bad.txt").read_text()
    qwen = {C.heading_of(p): p for p in C.paragraphs((D / "qwen_bad.txt").read_text())}
    k2 = {C.heading_of(p): p for p in C.paragraphs((D / "k2_bad.txt").read_text())}

    def fake(agent, spec, system, prompt, **kw):
        para = prompt.split("PARAGRAPH:\n", 1)[-1] if agent == "writer" else ""
        h = C.heading_of(para if agent == "writer" else prompt.split("TEXT:\n", 1)[1])
        if agent == "writer":
            src = qwen if spec == "qwen" else k2
            return R.Call(src.get(h, ""), spec, 1.0)
        if h == "Scope.":
            return R.Call('OBJECTION | omission | "Dedekind, Hecke and general automorphic" | x',
                          spec, 1.0)
        return R.Call("NO OBJECTIONS", spec, 1.0)
    monkeypatch.setattr(R, "call", fake)

    sec = W.write_section("bad", tmpl, Sheet(), "qwen", "inkling", mode="paragraph")
    by = {C.heading_of(p.template): p for p in sec.paras}
    assert by["No proof to read."].status == "restored"
    assert by["No proof to read."].text == by["No proof to read."].template
    assert "Double check" not in sec.text and "о" not in sec.text

    sec = W.write_section("bad", tmpl, Sheet(), "k2", "inkling", mode="paragraph")
    by = {C.heading_of(p.template): p for p in sec.paras}
    assert by["No proof to read."].status == "restored"       # linija / 1.75
    assert by["Heavy proofs."].status == "writer"
    assert by["Scope."].status == "restored"         # a valid "omission" → template back
    md = W.render_markdown([sec], Sheet())
    body = md.split("## Sources")[0]
    assert "Origin:" in body and "linija" not in body and "1.75" not in body
    assert "Appendix" in md and "Skeptic, omission, accepted" in md


# --- 2026-11-30: a small model put the archive's sha256 next to the Mathlib files;
# the checks passed it (a hex hash is not a number), and the Skeptic's correct
# objection was dropped because its quote ended with ” ---
_K2_TMPL = ("[CITED] Independent checkers have published:\n"
            "- Mathlib files byte-identical to the official cache (8,322 + 378).\n"
            "- con-leche accepts 1,468,418 declarations.")
_K2_NEW = ("[CITED] Independent checkers have published:\n"
           "- Mathlib files byte-identical to the official cache (8,322 + 378) with the joined "
           "archive sha256 9631b4f020199e580ba86178cb56c6e9b09f690c2369a80dc4334aa93f49c7fc;\n"
           "- con-leche accepts 1,468,418 declarations.")


def test_new_hash_from_fact_sheet_is_refused():
    why = C.check_all(_K2_TMPL, _K2_NEW)
    assert any("identifiers with digits" in w and "9631b4f0" in w for w in why), why
    # the same identifiers kept as they were are fine
    assert not C.check_numbers(_K2_TMPL + " Lean v4.33.1", _K2_TMPL + " Lean v4.33.1")
    assert any("v4.34" in w for w in C.check_numbers("Lean v4.33.1.", "Lean v4.34."))


def test_objection_quote_with_any_quotation_marks():
    for q in ("„with the joined archive sha256 9631b4f0”", "“with the joined archive sha256 9631b4f0”",
              "«with the joined archive sha256 9631b4f0»", "'with the joined archive sha256 9631b4f0’"):
        ans = f"OBJECTION | overstatement | {q} | the ORIGINAL does not give a hash."
        o = C.parse_objections(ans, _K2_TMPL, _K2_NEW)
        assert len(o) == 1 and o[0].valid, (q, o)


def test_stopped_report_continues_from_disk(monkeypatch):
    """2026-11-30: 12 paragraphs (~8 h of a small local model) lived only in RAM.
    Every answer is now saved when it arrives; a second run asks the model only
    what is missing, and saved answers still go through the checks."""
    from pse_riman.llm import roles as R
    from pse_riman.report import writer as W
    from pse_riman.report.facts import Sheet
    tmpl = (D / "template_bad.txt").read_text()
    k2 = {C.heading_of(p): p for p in C.paragraphs((D / "k2_bad.txt").read_text())}
    asked = []

    def fake(agent, spec, system, prompt, **kw):
        para = prompt.split("PARAGRAPH:\n", 1)[-1]
        h = C.heading_of(para)
        asked.append(h)
        if h == "Scope.":                       # this one "crashes" the first time
            return R.Call("", spec, 1.0, error="TimeoutError")
        return R.Call(k2.get(h, ""), spec, 1.0)
    monkeypatch.setattr(R, "call", fake)
    first = W.write_text("bad", tmpl, Sheet(), "k2", mode="paragraph")
    n_first = len(asked)
    assert n_first >= 3 and W.progress_path().exists()
    asked.clear()
    second = W.write_text("bad", tmpl, Sheet(), "k2", mode="paragraph")
    assert asked == ["Scope."]                  # only the failed one is asked again
    assert [(p.status, p.text) for p in first.paras] == [(p.status, p.text) for p in second.paras]
    by = {C.heading_of(p.template): p for p in second.paras}
    assert by["No proof to read."].status == "restored"     # checks still applied
    assert by["Heavy proofs."].status == "writer"
    # a half line at the end (killed while writing) is ignored
    with open(W.progress_path(), "a") as f:
        f.write('{"key": "abc", "te')
    asked.clear()
    W.write_text("bad", tmpl, Sheet(), "k2", mode="paragraph")
    assert asked == ["Scope."]
    # after the half line, a new answer is still saved and found
    monkeypatch.setattr(R, "call", lambda a, spec, s, pr, **kw: (asked.append("x"), R.Call(
        k2.get("Scope.", "") or "[OURS] **Scope.** x", spec, 1.0))[1])
    W.write_text("bad", tmpl, Sheet(), "k2", mode="paragraph")
    asked.clear()
    W.write_text("bad", tmpl, Sheet(), "k2", mode="paragraph")
    assert asked == []
