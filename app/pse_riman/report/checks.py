"""
Accuracy checks around the models (Andrej, 2026-11-26: "my priority is the
accuracy of the ideas that come out as the result").

Rule: ideas come ONLY from measured facts — the template paragraph, built from
the fact sheet, is the truth. The Writer may only RE-SAY one paragraph. Every
rewritten paragraph must pass every check below; otherwise the template
paragraph stays. The Skeptic's objections are accepted only if they quote text that
really exists; an accepted objection also brings the template back.

Each check returns a list of reasons (short); empty = passed.
The examples in the comments come from real errors in tests of
25/26 Nov 2026 (Qwen 3.5 9B and K2-Horizon 3.7B), when the app wrote in Serbian;
the English rules below are the same rules.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

TAGS = ("[OURS]", "[CITED]", "[CLAIM]")

# --------------------------------------------------------------------------- #
# paragraphs
# --------------------------------------------------------------------------- #
def paragraphs(text: str) -> list[str]:
    """Blank-line separated blocks; a markdown heading is a block of its own."""
    out, cur = [], []
    for ln in (text or "").splitlines():
        if not ln.strip():
            if cur:
                out.append("\n".join(cur)); cur = []
            continue
        if ln.lstrip().startswith("#"):
            if cur:
                out.append("\n".join(cur)); cur = []
            out.append(ln)
            continue
        cur.append(ln)
    if cur:
        out.append("\n".join(cur))
    return out


def join(paras: list[str]) -> str:
    return "\n\n".join(p.strip() for p in paras) + "\n"


def is_prose(p: str) -> bool:
    """Only prose paragraphs go to the Writer; headings, tables, lists, quotes and
    code stay exactly as the template made them."""
    s = p.lstrip()
    if not s or s.startswith(("#", "|", "- ", "* ", ">", "```", "1.")):
        return False
    return len(s) >= 80


def tag_of(p: str) -> str:
    s = p.lstrip()
    for t in TAGS:
        if s.startswith(t):
            return t
    return ""


_BOLD = re.compile(r"\*\*(.+?)\*\*")


def heading_of(p: str) -> str:
    m = _BOLD.search(p or "")
    return m.group(1).strip() if m else ""


# --------------------------------------------------------------------------- #
# numbers, with the word they belong to
# --------------------------------------------------------------------------- #
_NUMTOK = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)(?![\w])")
_WORD = re.compile(r"[A-Za-z][\w\-]*")


def _stem(w: str) -> str:
    return w.lower()[:5]


def number_tokens(text: str) -> list[str]:
    """Numbers exactly as written ('175,187', '56.6'): a changed form is a change."""
    return [m.group(1) for m in _NUMTOK.finditer(text or "")]


_DIGITWORD = re.compile(r"[\w.\-/:]*\d[\w.\-/:]*")


def digit_words(text: str) -> list[str]:
    """Every token with a digit in it, without punctuation at its ends."""
    out = []
    for m in _DIGITWORD.finditer(text or ""):
        w = m.group(0).strip(".-/:")
        if w and not w.isdigit():
            out.append(w)
    return out


def _words_after(text: str, end: int, n: int = 4) -> list[str]:
    return _WORD.findall(text[end:end + 60])[:n]


def _words_before(text: str, start: int, n: int = 4) -> list[str]:
    return _WORD.findall(text[max(0, start - 60):start])[-n:]


def _anchor(text: str, m: re.Match) -> str:
    """The word a number belongs to. Directly followed by a word ('56.6%
    files', '234 places') → that word; followed by punctuation ('200,000)',
    '(7)') → the nearest real word before it ('default', 'kcopy')."""
    rest = text[m.end():m.end() + 3].lstrip("% ")
    if rest[:1].isalpha():
        return _stem(_words_after(text, m.end(), 1)[0])
    lo, _ = _sentence_span(text, m.start(), m.end())
    for w in reversed(_WORD.findall(text[lo:m.start()])[-4:]):
        if len(w) >= 3:
            return _stem(w)
    return ""


def _unit(text: str, m: re.Match) -> str:
    """The word written right after a number, if any ('7 files' → 'files')."""
    rest = text[m.end():m.end() + 3].lstrip("% ")
    if rest[:1].isalpha():
        w = _words_after(text, m.end(), 1)
        return _stem(w[0]) if w and len(w[0]) >= 3 else ""
    return ""


_SENT_END = re.compile(r"[.!?:;](?=\s)")


def _sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    lo = max((m.end() for m in _SENT_END.finditer(text, 0, start)), default=0)
    m = _SENT_END.search(text, end)
    return lo, (m.start() if m else len(text))


def _near(text: str, num: str, stem: str, window: int = 6) -> bool:
    """Is `stem` within `window` words of `num`, inside the same sentence?"""
    for m in _NUMTOK.finditer(text):
        if m.group(1) != num:
            continue
        lo, hi = _sentence_span(text, m.start(), m.end())
        after = _WORD.findall(text[m.end():hi])[:window]
        before = _WORD.findall(text[lo:m.start()])[-window:]
        if stem in [_stem(w) for w in after + before]:
            return True
    return False


def check_numbers(tmpl: str, new: str) -> list[str]:
    """Same numbers, same written form, each next to the same word.
    Catches: '56.6% files' → '56.6% lines'; '175,187' → '1.75 million';
    new numbers such as '818,755' or '0 comments'."""
    why = []
    t_nums, n_nums = number_tokens(tmpl), number_tokens(new)
    extra = sorted(set(n_nums) - set(t_nums))
    missing = sorted(set(t_nums) - set(n_nums))
    if extra:
        why.append(f"new or changed numbers: {', '.join(extra[:6])}")
    # hashes, versions, names with digits ('9631b4f0…', 'v4.33.1', 'Robin1984') are
    # not numbers to _NUMTOK; one that the template paragraph does not have was
    # carried in from the fact sheet (K2, 2026-11-30: the archive's sha256 put
    # next to the Mathlib files)
    new_ids = sorted(set(digit_words(new)) - set(digit_words(tmpl)) - set(n_nums))
    if new_ids:
        why.append(f"new identifiers with digits: {', '.join(i[:20] for i in new_ids[:4])}")
    if missing:
        why.append(f"missing numbers: {', '.join(missing[:6])}")
    for m in _NUMTOK.finditer(tmpl):
        num, st = m.group(1), _anchor(tmpl, m)
        if num in n_nums and st and not _near(new, num, st):
            why.append(f"number {num} no longer stands next to '{st}…'")
    # a number may not get a new unit: '`kcopy` (7)' → '`kcopy` in 7 files'
    for m in _NUMTOK.finditer(new):
        num, u = m.group(1), _unit(new, m)
        if u and num in t_nums and not _near(tmpl, num, u):
            why.append(f"number {num} got a new word '{u}…'")
    return why


# --------------------------------------------------------------------------- #
# strength of claims
# --------------------------------------------------------------------------- #
# Words that make a claim stronger: may not appear MORE often than in the template.
STRONG = ("proved", "proven", "proves", "confirm", "certain", "undoubted", "no single",
          "never", "always", "complete", "guarante", "rules out", "definitiv", "final",
          "without error", "without a single", "absolute", "the only", "only one", "every",
          "each", "all ", "entire", "whole")
# Hedges and limits: every one in the template must survive.
HEDGES = ("author", "claim", "says", "caveat", "not checked", "not verified", "but", "only",
          "however", "expect", "probabl", "estimat", "perhaps", "may ", "might", "not",
          "cannot", "does not show", "[claim]", "community", "general", "does not make")
_NEG = re.compile(r"(?i)\b(not|no|none|never|without|nor|neither|cannot|isn't|aren't|doesn't|don't|didn't|wasn't|weren't|n't)\b")


def _count(text: str, stem: str) -> int:
    return len(re.findall(r"(?i)(?<!\w)" + re.escape(stem), text))


def check_strength(tmpl: str, new: str) -> list[str]:
    """No stronger words, no lost hedge, no flipped negation.
    Catches Qwen's 'there are no 0 errors' and 'confirms the claim of proof'."""
    why = []
    for s in STRONG:
        if _count(new, s) > _count(tmpl, s):
            why.append(f"stronger claim: '{s.strip()}…'")
    for h in HEDGES:
        if _count(tmpl, h) and not _count(new, h):
            why.append(f"lost hedge: '{h.strip()}…'")
    nt, nn = len(_NEG.findall(tmpl)), len(_NEG.findall(new))
    if nn != nt:
        why.append(f"number of negations changed ({nt} → {nn})")
    from ..vault.gate import _claims_proof
    claim, snt = _claims_proof(new)
    if claim and not _claims_proof(tmpl)[0]:
        why.append(f"claims a proof: '{snt[:80]}'")
    return why


# --------------------------------------------------------------------------- #
# language
# --------------------------------------------------------------------------- #
# Words of other languages that must not appear in the English text (the app
# used to write Serbian; a model may still slip back into it). Whole words, or a
# word start marked with *.
FOREIGN_WORDS = ("je", "nije", "nema", "samo", "koji", "koja", "koje", "što", "šta", "ali",
                 "fajl*", "modul", "modula", "teorem*", "dokaz*", "provjer*", "tvrdnj*",
                 "citiran*", "naše", "linija", "broj", "između", "također", "und", "der",
                 "die", "das", "nicht")


def _non_latin(text: str) -> list[str]:
    bad = set()
    for ch in text:
        if ch.isalpha() and not unicodedata.name(ch, "").startswith("LATIN"):
            bad.add(ch)
    return sorted(bad)


def check_language(new: str) -> list[str]:
    """Latin letters only; English only.
    Catches mixed scripts (Qwen once wrote Cyrillic letters inside Latin words)
    and words of another language."""
    why = []
    nl = _non_latin(new)
    if nl:
        why.append(f"letters outside the Latin alphabet: {''.join(nl[:10])}")
    low = new.lower()
    for w in FOREIGN_WORDS:
        pat = re.escape(w.rstrip("*")) + ("" if w.endswith("*") else r"(?![\w])")
        if re.search(r"(?<![\w])" + pat, low):
            why.append(f"word of another language: '{w.rstrip('*')}'")
    return why


# --------------------------------------------------------------------------- #
# shape
# --------------------------------------------------------------------------- #
_CODE = re.compile(r"`([^`]+)`")


def check_shape(tmpl: str, new: str) -> list[str]:
    """One paragraph, same label, same bold heading, same `code` names, similar length.
    Catches Qwen's invented paragraph 'Double check'."""
    why = []
    n = new.strip()
    if not n:
        return ["empty answer"]
    if len(paragraphs(n)) != 1:
        why.append(f"{len(paragraphs(n))} paragraphs instead of one")
    if tag_of(tmpl) != tag_of(n):
        why.append(f"label {tag_of(n) or '(none)'} instead of {tag_of(tmpl) or '(none)'}")
    if heading_of(tmpl) and heading_of(tmpl) != heading_of(n):
        why.append(f"heading '{heading_of(n)}' instead of '{heading_of(tmpl)}'")
    if set(_CODE.findall(tmpl)) != set(_CODE.findall(n)):
        why.append("changed names in `code`")
    r = len(n) / max(1, len(tmpl.strip()))
    if r < 0.5 or r > 1.6:
        why.append(f"length {r:.1f}× the original")
    return why


def check_all(tmpl: str, new: str) -> list[str]:
    """Every check; the paragraph is accepted only when this is empty."""
    return (check_shape(tmpl, new) + check_language(new) + check_numbers(tmpl, new)
            + check_strength(tmpl, new))


# --------------------------------------------------------------------------- #
# the Skeptic's answers
# --------------------------------------------------------------------------- #
KINDS = {"error": "error", "overstatement": "overstatement", "overstated": "overstatement",
         "omission": "omission"}


@dataclass
class Objection:
    kind: str
    quote: str
    why: str
    valid: bool = False
    reason: str = ""                     # why it was rejected

    def as_dict(self) -> dict:
        return dict(self.__dict__)


# every quotation mark a model may wrap a quote in (Inkling closed one with ” on 2026-11-30
# and its valid objection was thrown away as "not in the text")
QUOTE_MARKS = " \t„“”‟\"'‘’‚‛«»‹›*`"


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("**", "")).strip().lower()


def parse_objections(answer: str, original: str, text: str) -> list[Objection]:
    """Lines 'OBJECTION | kind | "quote" | explanation'. An error/overstatement must
    quote TEXT (the Writer's paragraph); an omission must quote ORIGINAL (the template).
    Quotes under 12 characters or not found verbatim are rejected — this is what
    removes objections about facts the skeptic simply was not shown."""
    out = []
    for ln in (answer or "").splitlines():
        if "|" not in ln or "objection" not in ln.lower():
            continue
        parts = [p.strip() for p in ln.split("|")]
        if len(parts) < 4:
            continue
        kind = KINDS.get(parts[1].lower().strip(" *"), "")
        quote = parts[2].strip(QUOTE_MARKS)
        o = Objection(kind or parts[1], quote, " | ".join(parts[3:]).strip())
        where = original if kind == "omission" else text
        if not kind:
            o.reason = "unknown kind"
        elif len(quote) < 12:
            o.reason = "quote too short"
        elif _norm_ws(quote) not in _norm_ws(where):
            o.reason = "quote not found in the " + ("original" if kind == "omission" else "text")
        else:
            o.valid = True
        out.append(o)
    return out


@dataclass
class Para:
    """One paragraph's history: where its text came from and why."""
    template: str
    text: str
    status: str = "template"             # template | writer | restored
    reasons: list = field(default_factory=list)
    objections: list = field(default_factory=list)
    writer: str = ""
    skeptic: str = ""
    rejected: str = ""                   # the Writer's text that failed the checks
