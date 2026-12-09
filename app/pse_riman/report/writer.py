"""
Texts for a human.

Every step of the app ends in a text that answers four questions: what we
did, why it matters, what came out, what this does NOT show. A text is made in
three layers:

  1. TEMPLATE  — always, without any AI, straight from the fact sheet. The app
                 is fully usable with no model at all.
  2. WRITER    — two modes. "paragraph" (the default): it re-says ONE prose
                 paragraph at a time, given only that paragraph and the few
                 facts that concern it (it is told it sees only part of the
                 facts). Every rewrite must pass checks.py — same numbers in the
                 same form next to the same words, no lost hedge or negation, no
                 stronger word, Latin script and English only, same label,
                 heading and shape — or the template paragraph stays.
                 "section": the Writer rewrites a whole section from the full
                 fact sheet; the GATE (below) removes every sentence with a
                 number not in the facts or claiming RH proved.
  3. SKEPTIC   — a different model compares each rewritten paragraph with its
                 template paragraph (also told it sees only part of the facts)
                 and reports errors, overstatements and omissions as quoted
                 lines. An objection whose quote really exists brings the
                 template paragraph back; the others are listed as rejected.
                 In "section" mode the Skeptic's objections (skeptic.py, with
                 its own gate) are shown next to the text, never silently merged.

Rule (Andrej Ristić, 2026-11-26): ideas come only from measured facts, never
from a model. The report says, per section, how many paragraphs are template,
how many the Writer re-said, and how many went back to the template, and why.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .. import config
from ..core import journal as J
from .facts import Sheet

# --------------------------------------------------------------------------- #
# numbers
# --------------------------------------------------------------------------- #
_NUM = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,  ]\d{3})+|\d+(?:[.,]\d+)?)(?![\w])")


def _norm(tok: str) -> list[str]:
    """'175,187' / '175.187' / '175 187' → '175187'; '2,6' → '2.6'."""
    t = tok.replace(" ", "").replace(" ", "")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", t):
        return [re.sub(r"[.,]", "", t), t.replace(",", ".")]
    return [t.replace(",", ".")]


def numbers_in(text: str) -> set:
    out = set()
    for m in _NUM.finditer(text or ""):
        out.update(_norm(m.group(1)))
    return out


# a sentence that REPORTS the author's claim is not itself a proof claim
_REPORTED = re.compile(r"(?i)\[CLAIM\]|\bsays\b|\bclaim\w*|\bauthor\w*|\breportedly\b|"
                       r"\baccording\s+to\b|\balleged\w*|\bpurported\w*")
SMALL_OK = {str(i) for i in range(0, 21)} | {"2026", "4.33.1", "4.36.0", "100", "50"}


def fmt(n) -> str:
    """English thousands: 175,187; decimals with a point."""
    if isinstance(n, bool):
        return "yes" if n else "no"
    if isinstance(n, int):
        return f"{n:,}"
    if isinstance(n, float):
        return f"{n:,.1f}"
    return str(n)


def form(n: int, one: str, few: str, many: str) -> str:
    """Noun/verb form after a number: 1 file, 2 files. (`few` is kept so that
    callers can stay language-neutral; English uses only one and many.)"""
    return one if abs(int(n)) == 1 else many


def pct(a: int, b: int) -> str:
    return fmt(round(100 * a / b, 1)) if b else "0"


# --------------------------------------------------------------------------- #
# the gate
# --------------------------------------------------------------------------- #
@dataclass
class GateReport:
    removed_numbers: list = field(default_factory=list)
    removed_claims: list = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.removed_numbers and not self.removed_claims


def gate(text: str, sheet: Sheet) -> tuple[str, GateReport]:
    from ..vault.gate import _claims_proof
    allowed = sheet.numbers() | SMALL_OK
    rep = GateReport()
    kept = []
    for para in text.split("\n"):
        sents = re.split(r"(?<=[.!?])\s+(?=[A-Z\"*\[(“])", para)
        out = []
        for snt in sents:
            bad = sorted(m.group(1) for m in _NUM.finditer(snt)
                         if not any(v in allowed for v in _norm(m.group(1))))
            if bad:
                rep.removed_numbers.append((snt.strip()[:300], bad))
                continue
            claim, _ = _claims_proof(snt)
            if claim and not _REPORTED.search(snt):
                rep.removed_claims.append(snt.strip()[:300])
                continue
            out.append(snt)
        kept.append(" ".join(out))
    return "\n".join(kept), rep


# --------------------------------------------------------------------------- #
# templates — the backbone
# --------------------------------------------------------------------------- #
def _f(s: Sheet, fid: str, default=None):
    f = s.facts.get(fid)
    return f.value if f else default


def t_what(s: Sheet) -> str:
    return (
        "## 1. What this is\n\n"
        "[CLAIM] On 20 November 2026 Levent Alpöge published a 4-page note in which he says "
        "that, working with Claude, he found a proof of the Riemann Hypothesis and of the "
        "generalized hypothesis (GRH) for Dirichlet L-functions. As the proof he published only "
        "code for Lean, a program that checks mathematical proofs step by step. An informal "
        "text of more than 250,000 pages was not published.\n\n"
        "This application does not decide whether the proof is correct. It reads the published "
        "code, measures it, runs what this machine can run, and keeps three kinds of sentence "
        "apart:\n"
        "- **[OURS]** — measured by this application, on this computer, and repeatable;\n"
        "- **[CITED]** — published by someone else, with a link;\n"
        "- **[CLAIM]** — said by the author, confirmed by no one.\n")


def t_source(s: Sheet) -> str:
    m = _f(s, "archive_match")
    sha = _f(s, "archive_sha_ours", "")
    out = ["## 2. Where it comes from, and whether it is that file\n"]
    if m:
        out.append(f"[OURS] The archive was downloaded in 14 parts from alpo.ge. The joined parts "
                   f"have sha256 `{sha[:16]}…`, the same as published by Sutherland (MIT) and "
                   f"leanprover-community. So we analyse exactly the bytes that others checked, "
                   f"not a changed copy.")
    else:
        out.append("[OURS] The archive hash does NOT match the published one (or the archive was "
                   "not downloaded). Everything below holds only for what is here, not for the "
                   "published archive.")
    if _f(s, "remark_match"):
        out.append("[OURS] The note remark.pdf is also byte-identical to the published one.")
    mh = _f(s, "mirror_head_diff")
    if mh:
        out.append(f"\n[OURS] An important detail: the community's GitHub copy (leanprover-"
                   f"community/riemann-hypothesis) on its main branch is no longer the same as the "
                   f"original. In it {fmt(mh[0])} files were changed (among them Main.lean and "
                   f"Statements.lean) and {fmt(mh[1])} files were removed as unnecessary. That is "
                   f"why this application runs its Lean checks on the original archive. This is not "
                   f"a mistake of the community — it is their work of simplification — but whoever "
                   f"reads their code is not reading exactly what the author published.")
    return "\n".join(out) + "\n"


def t_size(s: Sheet) -> str:
    files, lines = _f(s, "our_files", 0), _f(s, "our_lines", 0)
    thm = _f(s, "our_thm_lemma", 0)
    libs = s.data.get("libs", [])
    top = s.data.get("topics", [])
    out = ["## 3. How big it is and how it is built\n",
           f"[OURS] The archive has {fmt(files)} Lean files, {fmt(lines)} lines and "
           f"{fmt(thm)} theorems and lemmas. [CITED] For comparison: Mathlib, the largest shared "
           f"mathematical library for Lean, has {fmt(_f(s, 'mathlib_files', 0))} files in the "
           f"version the proof uses — this one proof has about "
           f"{fmt(_f(s, 'ratio_mathlib', 0))} times more. "
           f"An average file has {fmt(_f(s, 'avg_lines', 0))} lines.",
           "",
           f"[OURS] Comments in the code: {fmt(_f(s, 'our_comments', 0))}. The code itself has "
           f"no sentence of explanation for a human — only definitions and proofs.",
           "", "**Libraries** (files / lines):", ""]
    for name, n, ln in libs[:9]:
        out.append(f"- {name}: {fmt(n)} / {fmt(ln)}")
    if top:
        big = top[0]
        out += ["", f"[OURS] The largest topic is **{big[0]}**: {fmt(big[1])} files, that is "
                    f"{fmt(_f(s, 'top_topic_pct', 0.0))} % of all files.",
                "", "The ten largest topics:", ""]
        for name, n, ln in top[:10]:
            out.append(f"- {name}: {fmt(n)} files, {fmt(ln)} lines")
    out += ["", f"[OURS] From Main.lean to the deepest file runs a chain of "
                f"{fmt(_f(s, 'max_depth', 0))} imports. All {fmt(files)} files are in the import "
                f"closure of Main.lean — by the graph alone, none is surplus."]
    mh = _f(s, "mirror_head_diff")
    if mh:
        out.append(f"[OURS] But \"imported\" is not the same as \"needed\": the community later "
                   f"showed that {fmt(mh[1])} files can be removed and the proof still passes.")
    return "\n".join(out) + "\n"


def t_compare(s: Sheet) -> str:
    rows = s.data.get("compare", [])
    out = ["## 4. Our numbers next to the published ones\n",
           "| what | published | ours | |", "|---|---:|---:|---|"]
    for r in rows:
        if r["key"] == "archive_sha":
            continue
        mark = "✓" if r["status"] == "match" else ("≠" if r["status"] == "difference" else "—")
        out.append(f"| {r['en']} | {fmt(r['published'])} | {fmt(r['ours'])} | {mark} |")
    diffs = [r for r in rows if r["status"] == "difference"]
    if diffs:
        out += ["", "Differences and why:", ""]
        for r in diffs:
            out.append(f"- **{r['en']}** ({'+' if (r['diff'] or 0) > 0 else ''}{fmt(r['diff'])}): {r['why']}")
    shown = [r for r in rows if r["key"] != "archive_sha" and r["status"] in ("match", "difference")]
    same = sum(1 for r in shown if r["status"] == "match")
    if diffs:
        out.append(f"\n[OURS] Of {fmt(len(shown))} compared numbers, {fmt(same)} "
                   f"{form(same, 'matches', 'match', 'match')} to the last digit and "
                   f"{fmt(len(diffs))} {form(len(diffs), 'differs', 'differ', 'differ')} "
                   f"(above, with an explanation). "
                   "The archive hash is the same, so the differences come from how things are "
                   "counted, not from different code.")
    else:
        out.append(f"\n[OURS] All {fmt(len(shown))} compared numbers match to the last digit: "
                   "our analysis counts the same as the independent checkers.")
    return "\n".join(out) + "\n"


def t_good(s: Sheet) -> str:
    R = s.data.get("rules", {})
    n = lambda rid: R.get(rid, (0, 0))[0]                       # noqa: E731
    out = ["## 5. What holds up\n"]
    holes = sum(n(r) for r in ("sorry", "admit", "axiom-decl", "native_decide", "ofReduceBool",
                               "trustCompiler", "implemented_by", "extern", "unsafe",
                               "skipKernelTC", "debug-option"))
    if holes == 0:
        out.append("[OURS] In all the lines there is no `sorry` or `admit` (a hole in a proof), "
                   "no new axiom, no `native_decide` (trusting the compiler), no "
                   "`implemented_by`, `extern` or `unsafe`, and no option that switches off the "
                   "kernel check. These are the classic ways to \"prove\" something that is not "
                   "proved — none of them is used.")
    else:
        out.append(f"[OURS] ATTENTION: {fmt(holes)} critical constructions were found — see the "
                   f"\"Suspicious\" tab.")
    if n("io") == 0 and n("initialize") == 0 and n("eval") == 0:
        out.append("[OURS] The code neither reads nor writes files, starts no processes and has no "
                   "`initialize` or `#eval` — while compiling it does nothing outside mathematics.")
    if n("global-notation") == 0:
        out.append(f"[OURS] All notation is local ({fmt(n('local-notation'))} places) — it does "
                   f"not change the meaning of symbols in Mathlib.")
    if _f(s, "shadow_rh", 1) == 0:
        out.append("[OURS] The project does not define its own `RiemannHypothesis` or "
                   "`riemannZeta`. The file Statements.lean, where the statements are written, "
                   "imports only Mathlib — so the words in the statement mean what they mean in "
                   "Mathlib, not something the author set up.")
    l1 = s.data.get("level1")
    if l1 and l1.get("ok"):
        out.append("[OURS] Lean level 1 passed on this machine: Lean itself printed Mathlib's "
                   "definition of the Riemann Hypothesis and accepted that the author's wording "
                   "is the same statement (`rfl`).")
        if l1.get("mathlib_definition"):
            out.append("\n```\n" + l1["mathlib_definition"] + "\n```\n"
                       "Read as: for every complex number s — if ζ(s) = 0, s is not a trivial "
                       "zero (−2, −4, −6, …) and s is not 1, then the real part of s is exactly 1/2.")
    out += ["", "[CITED] Independent checkers (Sutherland, MIT; leanprover-community) "
                "have published:"]
    for k, f in s.facts.items():
        if k.startswith("cited_") and f.value == "passed":
            out.append(f"- {f.text}")
    return "\n".join(out) + "\n"


def t_bad(s: Sheet) -> str:
    R = s.data.get("rules", {})
    n = lambda rid: R.get(rid, (0, 0))                          # noqa: E731
    out = ["## 6. What does not hold up, or is weak\n",
           f"[OURS] **No proof to read.** There are {fmt(_f(s, 'our_lines', 0))} lines of code "
           "without a single comment and without a published text. Lean can confirm that every "
           "step is correct, but it cannot explain the idea.",
           ""]
    kx, kc, rt = n("kexactB"), n("kcopy"), n("run_tac")
    out.append(f"[OURS] **Bypassing the elaborator.** The tactic `kexactB` (defined in the project "
               f"itself) inserts a proof without the elaborator's type check: {fmt(kx[0])} places in "
               f"{fmt(kx[1])} files. `kcopy` ({fmt(kc[0])}) and `run_tac` ({fmt(rt[0])} places) do "
               f"something similar. The kernel still checks every declaration, so this does not by "
               f"itself make a false proof — but it means the kernel is the only barrier, and that "
               f"is why independent kernels (nanoda, con-leche, lean4lean) matter here.")
    hb = n("maxHeartbeats")
    out.append(f"\n[OURS] **Heavy proofs.** The whole project sets maxHeartbeats to "
               f"{fmt(_f(s, 'heartbeats_default_project', 0))} (Lean's default is "
               f"{fmt(_f(s, 'heartbeats_default_lean', 0))}), and {fmt(hb[1])} files set their own "
               f"value, at most {fmt(_f(s, 'heartbeats_max', 0))}. The proofs are written for a "
               f"machine to compute for a long time, not for a person to follow.")
    out.append("\n[CITED] **Build without a sandbox.** The first complete build (from which the "
               "export for the independent kernels was also made) was done on cloud machines "
               "without a sandbox. The code itself contains nothing dangerous (see above), but "
               "this is a caveat.")
    out.append("\n[CITED] **Scope.** \"GRH\" here means Dirichlet L-functions only. Dedekind, "
               "Hecke and general automorphic L-functions are not in the statements.")
    out.append("\n[OURS] **Dependence on Mathlib.** The statement is exactly as good as Mathlib's "
               "definition of the zeta function and of L-functions. If there is an error there, "
               "the check checks a wrong statement. This is a general caveat of every formal "
               "proof, but here there is no human text that would soften it.")
    top = s.data.get("topics", [])
    if top:
        line = (f"\n[OURS] **Disproportionately large areas.** {top[0][0]} alone has "
                f"{fmt(top[0][1])} files, that is {fmt(_f(s, 'top_topic_pct', 0.0))} % of all.")
        mh = _f(s, "mirror_head_diff")
        if mh:
            line += (f" The community's GitHub copy later removed {fmt(mh[1])} files as "
                     f"unnecessary, and the proof still passes.")
        out.append(line)
    return "\n".join(out) + "\n"


def t_unverified(s: Sheet) -> str:
    out = ["## 7. What was not checked\n"]
    for k, f in s.facts.items():
        if k.startswith("cited_") and f.value == "in progress":
            out.append(f"- [CITED, in progress] {f.text}")
    out.append("- [CITED] No mathematician has published a review of the proof, because there is "
               "no text to review.")
    r = s.data.get("level1")
    if not r:
        out.append("- [OURS] Lean level 1 has not been run on this machine yet.")
    elif not r.get("ok"):
        out.append(f"- [OURS] Lean level 1 did NOT pass on this machine: "
                   f"{r['run'].get('killed') or 'error'} (details in the Lean tab).")
    out.append("- Levels 2 and 3 (the axioms of the five theorems, module by module, and the "
               "kernel re-check of every module) are not part of this edition of PSE RIMAN; "
               "they are available on request from Zerava Technologies.")
    out.append("- The static analysis is a text search. It says WHERE to look; it proves "
               "nothing. Proof is the kernel's job.")
    return "\n".join(out) + "\n"


def t_map(s: Sheet) -> str:
    cc = s.data.get("concepts", [])
    out = ["## 8. Map: the note against the code\n",
           "The note lists 20 steps. Here, for every notion in those steps, is how many files and "
           "declarations in the code carry that name. [OURS, not reviewed] A name says what a file "
           "is ABOUT, not that it proves what the note claims.", "",
           "| notion | steps | files | declarations | mostly in |", "|---|---|---:|---:|---|"]
    for c in cc:
        where = ", ".join(w for w, _ in c["where"][:2]) or "—"
        out.append(f"| {c['en']} | {', '.join(map(str, c['steps']))} | {fmt(c['modules'])} | "
                   f"{fmt(c['decls'])} | {where} |")
    missing = [c["en"] for c in cc if c["modules"] == 0 and c["decls"] == 0]
    if missing:
        out.append(f"\n[OURS] Notions the note mentions that do NOT occur by name in the code: "
                   f"{', '.join(missing)}. That does not mean they are absent from the proof — only "
                   f"that they are not called that.")
    return "\n".join(out) + "\n"


def t_end(s: Sheet) -> str:
    R = s.data.get("rules", {})
    n = lambda rid: R.get(rid, (0, 0))                          # noqa: E731
    own = [(name, n(name)) for name in ("kexactB", "kcopy", "addDecl") if n(name)[0]]
    bypass = ""
    if own:
        bypass = (" It does, however, have its own ways around the elaborator (" + ", ".join(
            f"`{name}` {fmt(c)} {form(c, 'place', 'places', 'places')} in {fmt(f)} "
            f"{form(f, 'file', 'files', 'files')}" for name, (c, f) in own)
            + "): only the kernel checks those, so independent kernels are decisive here.")
    return ("## 9. Summary of the measurements\n\n"
            "[OURS] The code measured here is exactly what the author published (the archive "
            "hash matches), and it contains none of the usual shortcuts to a false proof "
            "(`sorry`, `native_decide`, new axioms)." + bypass + "\n\n"
            "[CITED] Scope: \"GRH\" here means Dirichlet L-functions only; Dedekind, Hecke and "
            "general automorphic L-functions are not in the statements.\n\n"
            "[CLAIM] Whether this settles the Riemann Hypothesis is the author's claim. This "
            "application does not judge it: it depends on whether Mathlib's definitions are "
            "right and whether the kernels are free of error, and on people being able to read "
            "and understand the argument.\n")


SECTIONS = [("what", t_what), ("source", t_source), ("size", t_size), ("compare", t_compare),
            ("good", t_good), ("bad", t_bad), ("unverified", t_unverified), ("map", t_map),
            ("end", t_end)]


# --------------------------------------------------------------------------- #
# step texts (one per step of the app)
# --------------------------------------------------------------------------- #
def step_text(step: str, s: Sheet) -> str:
    """Short text after a step: what we did / why / result / what it does NOT show."""
    if step == "download":
        ok = _f(s, "archive_match")
        return ("**Download.** Done: downloaded the 14 parts and the note and computed their "
                "hashes. Why: to know we are reading exactly the published bytes. "
                f"Result: the hash {'matches' if ok else 'does NOT match'} the published one. "
                "Does not show: anything about whether the proof is correct.")
    if step == "scan":
        return ("**Static analysis.** Done: read all "
                f"{fmt(_f(s, 'our_files', 0))} files as text, in "
                f"{fmt(_f(s, 'scan_seconds', 0))} s. Why: to count, draw the graph and find "
                "risky places. Result: see the comparison with the published numbers and the "
                "Suspicious tab. Does not show: that the proofs are correct — that is the "
                "kernel's job.")
    if step == "level1":
        r = s.data.get("level1") or {}
        res = "passed" if r.get("ok") else (r.get("run", {}).get("killed") or "did not pass / not run")
        return ("**Lean level 1.** Done: compiled the author's Statements.lean with only Mathlib "
                "and our Check.lean. Why: to make sure the statement means what Mathlib says. "
                f"Result: {res}. Does not show: anything about the proof — only about the "
                "statement.")
    if step.startswith("level"):
        return "**Levels 2 and 3** are not part of this edition; they are available on request."
    return ""


# --------------------------------------------------------------------------- #
# the AI layer over the templates
# --------------------------------------------------------------------------- #
WRITER_SYSTEM = (
    "You are the Writer in the PSE RIMAN application. You write in English, clearly, for an "
    "educated reader who is not a Lean expert. You get a LIST OF FACTS and the TEMPLATE TEXT of "
    "one section. Rewrite the section so it is easier to understand and better connected. "
    "RULES: (1) use ONLY numbers from the list of facts, no other; (2) every sentence with a "
    "fact starts with the label [OURS], [CITED] or [CLAIM] as in the template; (3) never claim "
    "that the Riemann Hypothesis is proved — that is the author's CLAIM; (4) add no new "
    "findings; (5) keep the section's markdown heading. Return only the text of the section.")
from .skeptic import SKEPTIC_SYSTEM, relevant      # noqa: E402,F401 (kept importable)

# mode "paragraph": one paragraph at a time, checks.py on every rewrite
WRITER_SYSTEM_PARA = (
    "You are the Writer in the PSE RIMAN application. You write plain English for an educated "
    "reader who is not a Lean expert. You get ONE PARAGRAPH of a report and a few facts with it. "
    "IMPORTANT: you see only a small part of the fact base — you do not know the rest, so you "
    "may not add, conclude or fill in anything. Your only job is to say the same paragraph more "
    "clearly. RULES: (1) the same meaning, no new claim, none left out; (2) every number exactly "
    "as in the paragraph, written the same way, next to the same words — do not round, do not "
    "turn into millions; (3) keep the label at the start ([OURS], [CITED] or [CLAIM]) and the "
    "bold heading **…** unchanged; (4) keep every hedge (but, only, the author claims, not "
    "checked …) and every negation; (5) do not strengthen (proved, confirmed, certain, none …); "
    "(6) never claim the Riemann Hypothesis is proved — that is the author's claim; (7) one "
    "paragraph, about the same length. Return only the rewritten paragraph, with no "
    "introduction or explanation.")
SKEPTIC_SYSTEM_PARA = (
    "You are the Skeptic in the PSE RIMAN application. You get the ORIGINAL (a paragraph the "
    "application built from measured facts — it is the measure of truth), the TEXT (the same "
    "paragraph as the Writer rewrote it) and a few facts. IMPORTANT: you too see only part of "
    "the fact base. If you cannot check something from the facts given, but it is in the "
    "ORIGINAL, it is NOT an error — do not report it. Compare the TEXT with the ORIGINAL and "
    "look for three things only: error (the TEXT says something the ORIGINAL does not say, or "
    "says it differently), overstatement (the TEXT is more certain or stronger than the "
    "ORIGINAL), omission (the TEXT left out something from the ORIGINAL, especially a hedge). "
    "Write each objection on one line, exactly like this:\nOBJECTION | kind | \"verbatim "
    "quote\" | short explanation\n"
    "where kind is: error, overstatement or omission. For an error or an overstatement quote "
    "verbatim from the TEXT; for an omission quote verbatim from the ORIGINAL what is missing. "
    "At most 5 lines. If there are no objections, write only: NO OBJECTIONS")

_KEY_SKIP = {"this", "here", "there", "that", "which", "only", "with", "from", "also", "have",
             "every", "each", "into", "than", "were", "been", "being", "they", "their", "what"}


def _keywords(text: str) -> set:
    """Content-word stems and `code` names of a paragraph (for picking facts)."""
    words = re.findall(r"[A-Za-z_][\w.\-]{3,}", text or "")
    return {w.lower()[:6] for w in words if w.lower() not in _KEY_SKIP}


def relevant_para(sheet: Sheet, text: str, limit: int = 15) -> str:
    """The facts that concern `text`: by number AND by key word (2026-11-26:
    numbers alone left out the maxHeartbeats facts, and Inkling then called
    correct numbers 'unconfirmed'). Slow local models read only these."""
    want, keys = numbers_in(text), _keywords(text)
    scored = []
    for f in sheet.facts.values():
        v = json.dumps(f.value, ensure_ascii=False, default=str)
        if len(v) > 400 and f.fid != "claim":
            continue
        hit_num = bool(numbers_in(v) & want)
        hit_key = len(keys & _keywords(f"{f.fid.replace('_', ' ')} {f.text}"))
        if f.fid == "claim" or hit_num or hit_key >= 2:
            src = f" (source: {f.source})" if f.source else ""
            scored.append((-(2 * hit_num + hit_key), f"[{f.fid}] [{f.tag}] {f.text}: {v}{src}"))
    scored.sort(key=lambda x: x[0])
    return "\n".join(s for _, s in scored[:limit])


MODE_KEY = "writer_mode"          # "paragraph" | "section"; empty = by machine


def mode_here() -> str:
    """How the Writer works on this machine. Paragraph mode is the default: the
    Writer re-says one paragraph at a time with only the facts that concern it,
    and every rewrite must pass checks.py. Whole sections were tried first
    (2026-12-04) and put true numbers next to the wrong thing, mislabelled cited
    checks as [OURS] and dropped hedges; paragraphs kept them, and were faster.
    The setting "writer_mode" overrides it."""
    try:
        from .. import settings as S
        m = S.get(MODE_KEY) or ""
    except Exception:                                   # noqa: BLE001
        m = ""
    if m in ("paragraph", "section"):
        return m
    return "paragraph"


@dataclass
class Section:
    key: str
    template: str
    text: str
    by: str                      # "template" or the writer spec
    gate: Optional[GateReport] = None
    skeptic: str = ""
    skeptic_by: str = ""
    error: str = ""
    skeptic_check: Optional[dict] = None   # the Skeptic Gate's marks (counts)
    skeptic_full: bool = False             # the skeptic saw the whole fact sheet
    skeptic_seconds: float = 0.0
    paras: list = field(default_factory=list)   # mode "paragraph": checks.Para, one per block

    def counts(self) -> dict:
        c = {"template": 0, "writer": 0, "restored": 0}
        for p in self.paras:
            c[p.status] = c.get(p.status, 0) + 1
        return c

    def rebuild(self) -> None:
        from . import checks as C
        self.text = C.join([p.text for p in self.paras])
        for p in self.paras:
            if p.status == "writer":
                self.by = p.writer
                break
        else:
            self.by = "template"


def _new_section(key: str, tmpl: str) -> Section:
    from . import checks as C
    sec = Section(key, tmpl, tmpl, "template")
    sec.paras = [C.Para(p, p) for p in C.paragraphs(tmpl)]
    return sec


def _strip_answer(t: str) -> str:
    t = (t or "").strip()
    if t.startswith("```"):
        t = t.strip("`").split("\n", 1)[-1]
    return t.strip()


PARA_TOKENS = 1500          # the Writer per paragraph; a model's profile may raise it

# Every model answer (both modes) is written to disk the moment it arrives,
# keyed by (role, model, system prompt, prompt). A stopped report (reboot,
# pause, crash) continues where it stopped: an identical question is not asked
# again — its saved answer goes through today's checks like a fresh one.
# (2026-11-30: 12 paragraphs, ~8 h of a small local model, existed only in RAM.)
PROGRESS_FILE = "paragraph_progress.jsonl"


def progress_path() -> Path:
    return config.DIR_REPORTS / PROGRESS_FILE


def _progress_key(role: str, spec: str, system: str, prompt: str) -> str:
    import hashlib
    return hashlib.sha256("\x00".join((role, spec, system, prompt)).encode()).hexdigest()


def _progress_get(key: str) -> Optional[dict]:
    p = progress_path()
    if not p.exists():
        return None
    hit = None
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(ln)
        except ValueError:                 # half a line from a kill: ignore it
            continue
        if d.get("key") == key:
            hit = d
    return hit


def _progress_put(key: str, role: str, spec: str, c) -> None:
    p = progress_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and p.stat().st_size:     # a half line from a kill must not swallow this one
        with open(p, "rb") as f:
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                with open(p, "ab") as g:
                    g.write(b"\n")
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"key": key, "role": role, "spec": spec, "text": c.text,
                            "seconds": round(getattr(c, "seconds", 0.0), 1),
                            "in": getattr(c, "in_tokens", 0), "out": getattr(c, "out_tokens", 0), "ts": time.strftime("%F %T")},
                           ensure_ascii=False) + "\n")
        f.flush()


def _call_saved(role: str, spec: str, system: str, prompt: str, max_tokens: int, cancel=None):
    """R.call, but an answer already on disk for the same question is reused,
    and a new non-empty answer is saved before anything else happens."""
    from ..llm import roles as R
    key = _progress_key(role, spec, system, prompt)
    d = _progress_get(key)
    if d is not None:
        # the original duration: time measurements (skeptic.record) stay true
        return R.Call(d["text"], spec, float(d.get("seconds") or 0.0), d.get("in", 0), d.get("out", 0)), True
    c = R.call(role, spec, system, prompt, max_tokens=max_tokens, cancel=cancel)
    if c.text:                             # errors are not saved: they are asked again
        _progress_put(key, role, spec, c)
    return c, False


def _write_para(sec: Section, sheet: Sheet, writer: str, cancel=None, on_line=None) -> None:
    """The Writer re-says each prose paragraph; every check must pass, or the
    template paragraph stays (reasons recorded)."""
    from ..llm import roles as R, llamaserver as LS
    from . import checks as C
    if not writer or writer == R.NONE:
        return
    for p in sec.paras:
        if cancel is not None and cancel.is_set():
            return
        if not C.is_prose(p.template):
            continue
        prompt = (f"FACTS FOR THIS PARAGRAPH (only part of the base):\n{relevant_para(sheet, p.template)}\n\n"
                  f"PARAGRAPH:\n{p.template}\n")
        c, again = _call_saved("writer", writer, WRITER_SYSTEM_PARA, prompt,
                               LS.para_tokens(writer, PARA_TOKENS), cancel)
        p.writer = writer
        if again and on_line:
            on_line(f"paragraph \"{C.heading_of(p.template) or p.template[:40]}\": the Writer's answer from disk")
        if not c.text:
            p.status, p.reasons = "restored", [f"the Writer did not answer: {c.error[:200]}"]
            continue
        new = _strip_answer(c.text)
        why = C.check_all(p.template, new)
        if why:
            p.status, p.reasons = "restored", why
            p.rejected = new
        else:
            p.text, p.status, p.reasons = new, "writer", []
    sec.rebuild()


def _skeptic_para(sec: Section, sheet: Sheet, skeptic: str, cancel=None) -> None:
    """The Skeptic reads only what the Writer changed, against the template paragraph.
    A valid objection (its quote really exists) brings the template back."""
    from ..llm import roles as R
    from . import checks as C
    if not skeptic or skeptic == R.NONE:
        return
    notes = []
    for p in sec.paras:
        if cancel is not None and cancel.is_set():
            break
        if p.status != "writer":
            continue
        prompt = (f"FACTS (only part of the base):\n{relevant_para(sheet, p.template)}\n\n"
                  f"ORIGINAL:\n{p.template}\n\nTEXT:\n{p.text}\n")
        c, _again = _call_saved("skeptic", skeptic, SKEPTIC_SYSTEM_PARA, prompt, 1200, cancel)
        p.skeptic = skeptic
        if not c.text:
            notes.append(f"(the Skeptic did not answer for \"{C.heading_of(p.template) or '…'}\": "
                         f"{c.error[:120]})")
            continue
        objs = C.parse_objections(c.text, p.template, p.text)
        p.objections = [o.as_dict() for o in objs]
        if any(o.valid for o in objs):
            p.text, p.status = p.template, "restored"
            p.reasons = [f"Skeptic ({o.kind}): {o.why[:160]}" for o in objs if o.valid]
    sec.skeptic_by = skeptic
    sec.skeptic = "\n".join(notes)
    sec.rebuild()


def write_section(key: str, tmpl: str, sheet: Sheet, writer: str, skeptic: str,
                  cancel: Optional[threading.Event] = None, mode: str = "") -> Section:
    sec = write_text(key, tmpl, sheet, writer, cancel, mode)
    add_skeptic(sec, sheet, skeptic, cancel)
    return sec


def write_text(key: str, tmpl: str, sheet: Sheet, writer: str,
               cancel: Optional[threading.Event] = None, mode: str = "") -> Section:
    """Phase 1 for one section: the writer (or the template)."""
    from ..llm import roles as R
    if (mode or mode_here()) == "paragraph":
        sec = _new_section(key, tmpl)
        _write_para(sec, sheet, writer, cancel)
        return sec
    sec = Section(key, tmpl, tmpl, "template")
    if writer and writer != R.NONE:
        prompt = (f"LIST OF FACTS:\n{sheet.as_text()}\n\nTEMPLATE TEXT OF THE SECTION:\n{tmpl}\n")
        c, _again = _call_saved("writer", writer, WRITER_SYSTEM, prompt, 3000, cancel)
        if c.text:
            cleaned, rep = gate(c.text, sheet)
            sec.gate = rep
            # too much removed → the template is safer
            if len(cleaned) >= 0.5 * len(c.text):
                sec.text, sec.by = cleaned, writer
            else:
                sec.error = "The Gate removed more than half of the Writer's text — the template is shown."
        else:
            sec.error = f"The Writer did not answer ({c.error}) — the template is shown."
    return sec


SKEPTIC_MAX_TOKENS = 3000        # a reasoning skeptic thinks first, then answers


def add_skeptic(sec: Section, sheet: Sheet, skeptic: str,
                cancel: Optional[threading.Event] = None,
                full: Optional[bool] = None) -> Section:
    """Phase 2 for one section: the skeptic reads the finished text. A section
    written paragraph by paragraph is read the same way (template vs rewrite)."""
    from ..llm import roles as R
    from . import skeptic as SK
    if sec.paras:
        _skeptic_para(sec, sheet, skeptic, cancel)
        return sec
    if skeptic and skeptic != R.NONE:
        full = SK.full_on() if full is None else full
        system, prompt = SK.prompt(sheet, sec.text, full)
        c, _again = _call_saved("skeptic", skeptic, system, prompt, SKEPTIC_MAX_TOKENS, cancel)
        if c.text:
            sec.skeptic, chk = SK.gate(c.text, sheet)
            sec.skeptic_check = {"false_alarms": len(chk.false_alarms),
                                 "unknown_numbers": sorted(set(chk.unknown_numbers))}
        else:
            sec.skeptic, sec.skeptic_check = f"(the Skeptic did not answer: {c.error})", None
        sec.skeptic_by, sec.skeptic_full = skeptic, full
        sec.skeptic_seconds = c.seconds
    return sec


def _stopped(cancel: Optional[threading.Event]) -> bool:
    return cancel is not None and cancel.is_set()


def write_all(sheet: Sheet, writer: str = "",
              on_progress: Optional[Callable[[str], None]] = None,
              cancel: Optional[threading.Event] = None, mode: str = "") -> list[Section]:
    """Phase 1: the writer writes every section; no skeptic runs meanwhile."""
    mode = mode or mode_here()
    out = []
    for i, (key, fn) in enumerate(SECTIONS, 1):
        if _stopped(cancel):
            break
        if on_progress:
            on_progress(f"Writer {i}/{len(SECTIONS)}: {key}")
        out.append(write_text(key, fn(sheet), sheet, writer, cancel, mode))
    return out


def has_skeptic(sec: Section, skeptic: str) -> bool:
    """This skeptic already answered this section (not an error, not another model)."""
    if sec.paras:
        # paragraph mode: every rewritten paragraph was read by this skeptic
        return all(p.skeptic == skeptic for p in sec.paras if p.status == "writer") \
            and sec.skeptic_by == skeptic and "the Skeptic did not answer" not in sec.skeptic
    return (bool(sec.skeptic) and sec.skeptic_by == skeptic
            and not sec.skeptic.startswith("(the Skeptic did not answer"))


def skeptic_all(sections: list[Section], sheet: Sheet, skeptic: str = "",
                on_progress: Optional[Callable[[str], None]] = None,
                cancel: Optional[threading.Event] = None,
                only_missing: bool = False) -> list[Section]:
    """Phase 2: the skeptic reads every finished section, one after another.
    `only_missing` continues an interrupted run: sections this skeptic already
    answered are kept."""
    from . import skeptic as SK
    full = SK.full_on()
    took = []
    for i, sec in enumerate(sections, 1):
        if _stopped(cancel):
            break
        if only_missing and has_skeptic(sec, skeptic):
            continue
        if on_progress:
            on_progress(f"Skeptic {i}/{len(sections)}: {sec.key}"
                        + (" (all facts)" if full else ""))
        add_skeptic(sec, sheet, skeptic, cancel, full)
        if sec.skeptic_check is not None:
            took.append(sec.skeptic_seconds)
    if took and not _stopped(cancel) and skeptic.startswith(("local:", "gguf:", "ollama:", "llamacpp:")):
        SK.record(full, took, sheet)          # the next estimate uses this machine's numbers
    return sections


def build_report(sheet: Sheet, writer: str = "", skeptic: str = "",
                 on_progress: Optional[Callable[[str], None]] = None,
                 cancel: Optional[threading.Event] = None,
                 on_written: Optional[Callable[[list], None]] = None,
                 mode: str = "") -> list[Section]:
    """Writer first for all sections, then the skeptic for all: the two local
    models never share the CPU (on the Acer only one fits in memory, and a load
    takes 1–3 min, so each is loaded once per report). `on_written` gets the
    sections after phase 1 (the caller saves them, so the writer's hours are not
    lost if phase 2 fails)."""
    try:
        out = write_all(sheet, writer, on_progress, cancel, mode)
        if on_written and out:
            on_written(out)
        return skeptic_all(out, sheet, skeptic, on_progress, cancel)
    finally:
        if any((x or "").startswith("llamacpp:") for x in (writer, skeptic)):
            from ..llm import llamaserver
            llamaserver.stop()


def latest_json() -> Optional[Path]:
    files = sorted(config.DIR_REPORTS.glob("report_*.json"))
    return files[-1] if files else None


def load_sections(p: Path) -> list[Section]:
    out = []
    for d in json.loads(Path(p).read_text(encoding="utf-8")):
        g = d.get("gate")
        out.append(Section(d["key"], d["template"], d["text"], d["by"],
                           GateReport(**g) if g else None, d.get("skeptic", ""),
                           d.get("skeptic_by", ""), d.get("error", ""),
                           d.get("skeptic_check"), d.get("skeptic_full", False),
                           d.get("skeptic_seconds", 0.0)))
        if d.get("paras"):
            from . import checks as C
            out[-1].paras = [C.Para(**x) for x in d["paras"]]
    return out


def render_markdown(sections: list[Section], sheet: Sheet) -> str:
    from . import checks as C
    head = (f"# PSE RIMAN — report on the Lean formalization of the Riemann Hypothesis\n\n"
            f"Made: {sheet.made}. Machine: {(_f(sheet, 'machine') or {}).get('cpu', '')}.\n\n"
            "Labels: **[OURS]** measured by this application · **[CITED]** published by someone "
            "else, with a link · **[CLAIM]** said by the author, unconfirmed.\n")
    if any(s.paras for s in sections):
        head += ("\nAll content comes from measured facts. The Writer (a model) may only "
                 "rephrase a paragraph; every rephrased paragraph passed the checks of numbers, "
                 "hedges, language and shape, and the Skeptic. Where it did not, the text the "
                 "application built itself (the template) stands.\n")
    body, appendix = [], []
    for s in sections:
        body.append(s.text.strip())
        if s.paras:
            c = s.counts()
            meta = (f"\n*Origin: {c.get('template', 0)} paragraphs from the template, "
                    f"{c.get('writer', 0)} rephrased by the Writer ({s.by}), "
                    f"{c.get('restored', 0)} restored to the template.*")
        else:
            meta = f"\n*Written by: {s.by}.*"
        if s.error:
            meta += f" *{s.error}*"
        if s.gate and not s.gate.clean:
            meta += (f" *The Gate removed {len(s.gate.removed_numbers)} sentences with a number "
                     f"that is not in the facts and {len(s.gate.removed_claims)} with a claim of proof.*")
        body.append(meta)
        if s.skeptic:
            seen = "all facts" if s.skeptic_full else "part of the facts"
            body.append(f"\n> **Skeptic** ({s.skeptic_by}; saw: {seen}):\n> "
                        + s.skeptic.replace("\n", "\n> "))
            k = s.skeptic_check or {}
            if k.get("false_alarms") or k.get("unknown_numbers"):
                body.append(f"\n*Gate for the Skeptic: {k.get('false_alarms', 0)} possible false alarms"
                            f" and {len(k.get('unknown_numbers') or [])} unknown numbers are "
                            "marked with ⚠.*")
        title = next((p.template for p in s.paras if p.template.lstrip().startswith("#")), s.key)
        for p in s.paras:
            if p.status == "template" and not p.objections:
                continue
            h = C.heading_of(p.template) or p.template.strip()[:60]
            line = f"- {title.strip('# ')} — \"{h}\": **{p.status}**"
            if p.reasons:
                line += " — " + "; ".join(p.reasons[:4])
            appendix.append(line)
            for o in p.objections:
                mark = "accepted" if o.get("valid") else f"rejected ({o.get('reason')})"
                appendix.append(f"    - Skeptic, {o.get('kind')}, {mark}: \"{o.get('quote', '')[:120]}\" "
                                f"— {o.get('why', '')[:200]}")
    src = ["\n## Sources\n",
           "- Alpöge, remark.pdf — https://alpo.ge/remark.pdf",
           "- Sutherland (MIT), verification files — https://math.mit.edu/~drew/grh/",
           "- leanprover-community/riemann-hypothesis, verification/NOTES.md — "
           "https://github.com/leanprover-community/riemann-hypothesis"]
    app = (["\n## Appendix: what the Writer and the Skeptic did\n"] + appendix) if appendix else []
    return head + "\n\n".join(body) + "\n" + "\n".join(src) + "\n" + "\n".join(app) + "\n"


def save(sections: list[Section], sheet: Sheet) -> Path:
    config.DIR_REPORTS.mkdir(parents=True, exist_ok=True)
    md = render_markdown(sections, sheet)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    p = config.DIR_REPORTS / f"report_{stamp}.md"
    p.write_text(md, encoding="utf-8")
    (config.DIR_REPORTS / "report_latest.md").write_text(md, encoding="utf-8")
    (config.DIR_REPORTS / f"report_{stamp}.json").write_text(json.dumps(
        [s.__dict__ | {"gate": (s.gate.__dict__ if s.gate else None),
                       "paras": [p.__dict__ for p in s.paras]} for s in sections],
        ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    sheet.save_export(config.DIR_REPORTS, stamp)      # the same facts, for other readers
    J.log(J.REPORT, "writer", {"file": p.name, "sections": len(sections),
                               "by": sorted({s.by for s in sections})}, subject=p.name,
          verdict="issued")
    return p
