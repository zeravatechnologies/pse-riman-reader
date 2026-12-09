"""
The Fetcher and the Unpacker.

fetch_all()   the 14 parts + remark.pdf through the Guardian's egress (resume,
              HTML refused), then sha256 of the JOINED parts against the
              published value. A mismatch is never "fixed": it is reported.
unpack()      streams the joined parts through gzip+tar into data/src with
              Python's 'data' filter: no absolute paths, no '..', no links,
              no devices; only regular files and directories.
"""
from __future__ import annotations

import hashlib
import io
import tarfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .. import config
from ..core import journal as J


def status() -> dict:
    parts = [config.DIR_DOWNLOAD / n for n in config.ARCHIVE_PARTS]
    have = [p for p in parts if p.exists()]
    return {"parts_have": len(have), "parts_total": len(parts),
            "bytes": sum(p.stat().st_size for p in have),
            "remark": (config.DIR_DOWNLOAD / config.REMARK_NAME).exists(),
            "unpacked": (config.LEAN_ROOT / "src" / "Main.lean").exists(),
            "analysed": config.ANALYSIS_DB.exists()}


def fetch_all(on_progress: Optional[Callable[[str, int, int], None]] = None,
              cancel: Optional[threading.Event] = None) -> dict:
    from ..guardian.egress import egress
    from ..pse import path as PATH, measure as M
    config.DIR_DOWNLOAD.mkdir(parents=True, exist_ok=True)
    names = config.ARCHIVE_PARTS + [config.REMARK_NAME]
    for n in names:
        dest = config.DIR_DOWNLOAD / n
        if dest.exists():
            continue
        egress().download(config.PRIMARY_BASE + n, dest, cancel=cancel,
                          on_progress=(lambda g, t, n=n: on_progress(n, g, t)) if on_progress else None,
                          max_bytes=64 * 2**20)
    res = verify()
    PATH.work("fetcher", [M.Action("downloads through the Guardian", "o", checked=True)],
              note="hash OK" if res["archive_ok"] else "hash does NOT match")
    return res


def verify() -> dict:
    h = hashlib.sha256()
    size = 0
    for n in config.ARCHIVE_PARTS:
        with open(config.DIR_DOWNLOAD / n, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
                size += len(chunk)
    sha = h.hexdigest()
    rp = config.DIR_DOWNLOAD / config.REMARK_NAME
    rsha = hashlib.sha256(rp.read_bytes()).hexdigest() if rp.exists() else ""
    res = {"archive_sha256": sha, "archive_size": size,
           "archive_ok": sha == config.ARCHIVE_SHA256 and size == config.ARCHIVE_SIZE,
           "remark_sha256": rsha, "remark_ok": rsha == config.REMARK_SHA256}
    J.log(J.INGEST, "fetcher", res, subject="archive",
          verdict="ok" if res["archive_ok"] else "mismatch")
    return res


class _Cat(io.RawIOBase):
    def __init__(self, files):
        self.fs = [open(f, "rb") for f in files]
        self.i = 0
        self.done = 0

    def readable(self):
        return True

    def readinto(self, b):
        while self.i < len(self.fs):
            n = self.fs[self.i].readinto(b)
            if n:
                self.done += n
                return n
            self.fs[self.i].close()
            self.i += 1
        return 0


def unpack(on_progress: Optional[Callable[[int, int], None]] = None,
           cancel: Optional[threading.Event] = None) -> dict:
    from ..pse import path as PATH, measure as M
    v = verify()
    if not v["archive_ok"]:
        raise RuntimeError("the archive hash does not match the published one — unpacking refused")
    out = config.DIR_SRC
    out.mkdir(parents=True, exist_ok=True)
    cat = _Cat([config.DIR_DOWNLOAD / n for n in config.ARCHIVE_PARTS])
    skipped, n, size, t0 = [], 0, 0, time.time()
    with tarfile.open(fileobj=io.BufferedReader(cat, 1 << 20), mode="r|gz") as tf:
        for m in tf:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("stopped")
            if not (m.isfile() or m.isdir()):
                skipped.append(m.name)
                continue
            tf.extract(m, out, filter="data")
            n += 1
            size += m.size
            if on_progress and n % 2000 == 0:
                on_progress(cat.done, config.ARCHIVE_SIZE)
    res = {"members": n, "bytes": size, "skipped_non_regular": skipped[:20],
           "seconds": round(time.time() - t0)}
    J.log(J.INGEST, "unpacker", res, subject="archive", verdict="unpacked")
    PATH.work("unpacker", [M.Action("unpacks safely", "s", checked=True)])
    return res
