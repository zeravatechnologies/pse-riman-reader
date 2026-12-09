"""
What the Skeptic sees, and the Gate over what it says.

  1. the instructions say plainly whether it got ALL facts or only a part, and
     that a fact it does not see is "cannot check", not "does not exist";
  2. the short sheet picks facts by the section's numbers AND its words
     (nanoda, sandbox, hash …), shortens long values instead of dropping them;
  3. optionally (setting "skeptic_full_sheet", default off) the skeptic gets the
     WHOLE sheet, always first and byte-identical, so a llama-server that keeps
     its prompt cache reads it once for the whole report, not once per section;
  4. the Skeptic Gate: an "it is not in the facts" remark whose fact IS in the
     full sheet, and a number that is in no fact, are marked for the reader.
     Nothing is deleted: the reader sees the remark and the mark.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .facts import Sheet

FULL_KEY = "skeptic_full_sheet"

SKEPTIC_SYSTEM = (
    "You are the Skeptic in the PSE RIMAN application. You get facts and the text of a "
    "section. Find at most 5 weaknesses: a claim that does not follow from the facts, an "
    "exaggeration, something missing, a wrong label [OURS]/[CITED]/[CLAIM]. When you refer to "
    "a fact, give its ID in square brackets, e.g. [our_files]. Write in English, short points. "
    "If there are no weaknesses, write: \"No objections.\"")
PART_NOTE = (
    "IMPORTANT: you get only PART of the facts, those that seem tied to this text. If you do "
    "not see something from the text among them, do NOT claim it does not exist — write "
    "\"cannot check from the facts given\".")
FULL_NOTE = "You get ALL the facts the application has."

_STOP = {"files", "lines", "number", "numbers", "project", "published", "source", "level",
         "total", "which", "there", "these", "those", "where", "about", "declarations",
         "theorems", "theorem", "ours", "cited", "claim", "lean", "mathlib"}
_WORD = re.compile(r"[0-9A-Za-z_]{5,}")
_HEX = re.compile(r"\b[0-9a-f]{7,64}\b")
# how the texts name a thing vs how the facts name it
_SYN = {"hash": "sha256", "hashes": "sha256", "axiom": "axiom", "kernel": "kernel"}


def _keys(f) -> set:
    words = {w.lower() for w in _WORD.findall(f"{f.fid.replace('_', ' ')} {f.text}")}
    return {w for w in words if w not in _STOP and not w.isdigit()}


def _line(f, max_value: int = 300) -> str:
    v = f.value if not isinstance(f.value, (list, dict)) else json.dumps(
        f.value, ensure_ascii=False, default=str)
    v = str(v)
    if len(v) > max_value:
        v = v[:max_value] + " …(shortened)"
    src = f" (source: {f.source})" if f.source else ""
    return f"[{f.fid}] [{f.tag}] {f.text}: {v}{src}"


def _rare_numbers(sheet: Sheet, most: int = 2) -> set:
    """Numbers that occur in at most `most` facts: only those point at a fact."""
    from .writer import numbers_in
    seen: dict = {}
    for f in sheet.facts.values():
        for n in numbers_in(f"{f.text} {json.dumps(f.value, ensure_ascii=False, default=str)}"):
            seen[n] = seen.get(n, 0) + 1
    return {n for n, c in seen.items() if c <= most}


def facts_for(sheet: Sheet, text: str, limit: int = 80, rare: set | None = None) -> list:
    """Facts tied to `text`: by its numbers first, then by its words. With
    `rare`, only those numbers count (the Skeptic Gate's stricter link)."""
    from .writer import numbers_in, SMALL_OK
    want = numbers_in(text) - SMALL_OK
    if rare is not None:
        want &= rare
    low = (text or "").lower()
    low += " " + " ".join(v for k, v in _SYN.items() if k in low)
    hexes = set(_HEX.findall(low))
    by_num, by_word = [], []
    for f in sheet.facts.values():
        if f.fid == "claim":
            by_num.insert(0, f)
            continue
        v = json.dumps(f.value, ensure_ascii=False, default=str)
        if numbers_in(f"{f.text} {v}") & want or any(h in v for h in hexes):
            by_num.append(f)
            continue
        hits = sum(1 for k in _keys(f) if k in low)
        if hits >= 2 or any(k in low for k in f.fid.lower().split("_") if len(k) >= 5
                            and k not in _STOP):
            by_word.append((hits, f))
    by_word.sort(key=lambda x: -x[0])
    return (by_num + [f for _, f in by_word])[:limit]


def relevant(sheet: Sheet, text: str, limit: int = 80) -> str:
    return "\n".join(_line(f) for f in facts_for(sheet, text, limit))


def full_on() -> bool:
    try:
        from .. import settings as S
        return bool(S.get(FULL_KEY, False))
    except Exception:                                   # noqa: BLE001
        return False


def prompt(sheet: Sheet, text: str, full: bool) -> tuple[str, str]:
    """(system, user). With `full`, everything before the section text is the
    same for every section, so a prompt cache can reuse it."""
    if full:
        return (f"{SKEPTIC_SYSTEM} {FULL_NOTE}",
                f"ALL FACTS:\n{sheet.as_text()}\n\nTEXT OF THE SECTION:\n{text}\n")
    return (f"{SKEPTIC_SYSTEM} {PART_NOTE}",
            f"FACTS (part, tied to this text):\n{relevant(sheet, text)}\n\n"
            f"TEXT OF THE SECTION:\n{text}\n")


# --------------------------------------------------------------------------- #
# 4. the Skeptic Gate
# --------------------------------------------------------------------------- #
_ABSENT = re.compile(
    r"(?i)(not|no|none|without|outside)\s+(\w+\s+){0,3}?"
    r"(in\s+(the\s+)?)?(facts?|data|sources?|supported|confirm\w*|backed)"
    r"|(facts?|data)\s+(\w+\s+){0,2}?(do(es)?\s+not|don't|doesn't|lacks?|never)\s+(\w+\s+){0,1}?"
    r"(exist|contain|mention|show|state|include)\w*"
    r"|unsupported|unsubstantiated|unconfirmed|not\s+backed|invented|made\s+up|fabricat\w*")
_ID = re.compile(r"\[([a-z][a-z0-9_]{2,})\]")


@dataclass
class SkepticCheck:
    false_alarms: list = field(default_factory=list)     # [(line no., [fid, …])]
    unknown_numbers: list = field(default_factory=list)  # numbers in no fact

    @property
    def clean(self) -> bool:
        return not self.false_alarms and not self.unknown_numbers


def gate(text: str, sheet: Sheet) -> tuple[str, SkepticCheck]:
    """Mark, line by line: a "not in the facts" remark whose fact exists in the
    full sheet, and any number that no fact contains."""
    from .writer import _NUM, _norm, SMALL_OK
    allowed = sheet.numbers() | SMALL_OK
    rare = _rare_numbers(sheet)
    rep = SkepticCheck()
    out = []
    for i, ln in enumerate((text or "").split("\n")):
        marks = []
        if _ABSENT.search(ln):
            cited = {m for m in _ID.findall(ln) if m in sheet.facts}
            # a number that sits in many facts (175,187) ties the line to nothing in particular
            found = [f.fid for f in facts_for(sheet, ln, limit=6, rare=rare)
                     if f.fid != "claim" and f.fid not in cited][:3]
            if found:
                rep.false_alarms.append((i, found[:3]))
                marks.append("the fact does exist in the full list ["
                             + ", ".join(found[:3]) + "] — possible false alarm")
        # same comparison as the writer's Gate: 175,187 = 175.187 = 175187
        bad = sorted({m.group(1) for m in _NUM.finditer(ln)
                      if not any(v in allowed for v in _norm(m.group(1)))})
        if bad:
            rep.unknown_numbers.extend(bad)
            marks.append("number " + ", ".join(bad) + " is in no fact")
        out.append(ln + "".join(f" ⚠ *Gate: {m}.*" for m in marks))
    return "\n".join(out), rep


# --------------------------------------------------------------------------- #
# 3. how long: an estimate for THIS machine, from measurements where there are
# --------------------------------------------------------------------------- #
MEASURED_KEY = "skeptic_measured"
# seeds, used until this machine has its own measurement (Dell, 2026-11-25:
# Inkling as skeptic ~570 s per section with the short sheet; reads ~6.3 tok/s)
SEED = {"dell": {"part_s": 570.0, "read_tok_s": 6.3},
        "acer": {"part_s": 1200.0, "read_tok_s": 3.0},      # estimate, not measured
        "generic": {"part_s": 900.0, "read_tok_s": 4.0}}
CHARS_PER_TOKEN = 3.3


def measured() -> dict:
    try:
        from .. import settings as S
        return dict(S.get(MEASURED_KEY) or {})
    except Exception:                                   # noqa: BLE001
        return {}


SHEET_TOKENS_KEY = "skeptic_sheet_tokens"
SHEET_TOKENS_DEFAULT = 4300            # the Dell's sheet, 2026-11-26: 103 facts


def sheet_tokens(sheet: Sheet) -> int:
    return int(len(sheet.as_text()) / CHARS_PER_TOKEN)


def record(full: bool, seconds: list, sheet: Sheet | None = None) -> None:
    """Remember what one skeptic phase took on this machine (and the sheet size,
    so the window can estimate without building the sheet)."""
    from .. import settings as S
    from .. import machine as M
    if sheet is not None:
        S.set_(SHEET_TOKENS_KEY, sheet_tokens(sheet))
    if not seconds:
        return
    m = measured()
    key = f"{M.profile().key}:{'full' if full else 'part'}"
    m[key] = {"first_s": seconds[0], "rest_s": (sum(seconds[1:]) / len(seconds[1:])
                                                 if len(seconds) > 1 else seconds[0]),
              "n": len(seconds)}
    S.set_(MEASURED_KEY, m)


def estimate(sheet, sections: int, skeptic: str) -> dict:
    """Minutes for the skeptic phase, without and with the full sheet. `sheet`
    is a Sheet, or None for the size remembered from the last run."""
    from .. import machine as M
    from .. import settings as S
    p = M.profile()
    if not skeptic.startswith(("local:", "gguf:", "ollama:")):
        return {"local": False}
    seed = SEED.get(p.key, SEED["generic"])
    m = measured()
    part = m.get(f"{p.key}:part")
    part_s = part["rest_s"] if part else seed["part_s"]
    sheet_tok = sheet_tokens(sheet) if sheet is not None else int(
        S.get(SHEET_TOKENS_KEY) or SHEET_TOKENS_DEFAULT)
    read_s = sheet_tok / seed["read_tok_s"]
    full = m.get(f"{p.key}:full")
    if full:
        full_min = (full["first_s"] + full["rest_s"] * (sections - 1)) / 60
        full_max = full_min
    else:
        full_min = (part_s * sections + read_s) / 60          # the server reuses the sheet
        full_max = (part_s + read_s) * sections / 60          # it reads it every time
    return {"local": True, "machine": p.label, "part_min": part_s * sections / 60,
            "full_min": full_min, "full_max": full_max, "sheet_tokens": int(sheet_tok),
            "part_measured": bool(part), "full_measured": bool(full)}


def estimate_text(e: dict) -> str:
    if not e.get("local"):
        return "Online Skeptic: the full list does not slow it down noticeably (the provider's server reads it)."
    def mm(x):
        return f"~{round(x / 5) * 5 or 1} min" if x < 120 else f"~{x / 60:.1f} h"
    base = f"On this machine ({e['machine']}): without the full list {mm(e['part_min'])}"
    base += "" if e["part_measured"] else " (estimate)"
    if e["full_measured"]:
        return base + f"; with the full list {mm(e['full_min'])} (measured)."
    return (base + f"; with the full list {mm(e['full_min'])} if the server keeps the list, "
            f"up to {mm(e['full_max'])} if it reads it every time (list ≈ {e['sheet_tokens']} tokens; "
            "an estimate until measured).")
