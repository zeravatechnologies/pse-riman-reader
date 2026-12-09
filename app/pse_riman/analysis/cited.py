"""
Citer: snapshots of the published verification pages, so a CITED card always
says WHEN it was read and WHAT exactly was there (sha256 of the snapshot).
"Refresh" fetches again and shows what changed since the last snapshot.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import re
import time
from pathlib import Path

from .. import config
from ..core import journal as J

PAGES = {
    "sutherland": "https://math.mit.edu/~drew/grh/",
    "notes": "https://raw.githubusercontent.com/leanprover-community/riemann-hypothesis/main/verification/NOTES.md",
}


def _text(raw: str) -> str:
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", raw)
    t = re.sub(r"(?i)<br\s*/?>|</(p|tr|li|h\d|div)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def refresh() -> dict:
    from ..guardian.egress import egress
    out = {}
    for key, url in PAGES.items():
        r = egress().get(url, max_bytes=4 * 2**20)
        raw = r.text()
        text = _text(raw) if key == "sutherland" else raw
        sha = hashlib.sha256(raw.encode()).hexdigest()
        d = config.DIR_CITED
        d.mkdir(parents=True, exist_ok=True)
        prev = d / f"{key}_latest.txt"
        old = prev.read_text() if prev.exists() else ""
        stamp = time.strftime("%Y%m%d_%H%M%S")
        (d / f"{key}_{stamp}.txt").write_text(text)
        prev.write_text(text)
        meta = {"url": url, "sha256": sha, "fetched": time.strftime("%Y-%m-%d %H:%M"),
                "status": r.status, "changed": bool(old) and old != text}
        (d / f"{key}_latest.json").write_text(json.dumps(meta, indent=1))
        diff = list(difflib.unified_diff(old.splitlines(), text.splitlines(), "before", "now",
                                         lineterm="", n=0)) if old else []
        out[key] = meta | {"diff": diff[:200]}
        J.log(J.INGEST, "citer", {k: v for k, v in meta.items()}, subject=key,
              verdict="changed" if meta["changed"] else "same")
    return out


def latest(key: str) -> dict:
    d = config.DIR_CITED
    try:
        meta = json.loads((d / f"{key}_latest.json").read_text())
        meta["text"] = (d / f"{key}_latest.txt").read_text()
        return meta
    except (OSError, ValueError):
        return {}
