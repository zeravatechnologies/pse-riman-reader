"""The whole report without a window, the same path as the "Write the report" button.

Usage (from the app/ folder):
  .venv/bin/python report_cli.py writer    phase 1: the Writer for every section, then save
  .venv/bin/python report_cli.py skeptic   phase 2: the Skeptic on the last saved report
  .venv/bin/python report_cli.py all       both phases one after the other
  .venv/bin/python report_cli.py facts     only the facts (facts_latest.json), no model, seconds
Options:  --writer SPEC  --skeptic SPEC  (otherwise this machine's pair: roles.defaults_here())
          --fresh   do not use saved answers (vault/reports/paragraph_progress.jsonl is
                    renamed to paragraph_progress.<time>.jsonl; nothing is deleted)

An interruption (restart, shutdown, crash) does not lose work: every model answer
(both modes) is written to disk the moment it arrives, so running the same phase
again asks the model only what is missing.

There are two separate phases because two local models may not fit in memory
together; each phase saves its result, so the Writer's hours are not lost if the
Skeptic fails.
Result: vault/reports/report_latest.md (+ .json with the origin of every paragraph)."""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pse_riman import config  # noqa: E402

config.ensure_vault()
from pse_riman import machine  # noqa: E402
from pse_riman.llm import roles as R  # noqa: E402
from pse_riman.report import facts as F, writer as W  # noqa: E402


def say(s: str) -> None:
    print(time.strftime("%F %T"), s, flush=True)


def counts(secs) -> str:
    tot = {}
    for s in secs:
        if s.paras:
            for k, v in s.counts().items():
                tot[k] = tot.get(k, 0) + v
        else:
            tot[s.by or "template"] = tot.get(s.by or "template", 0) + 1
    return ", ".join(f"{k}: {v}" for k, v in sorted(tot.items()))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=("writer", "skeptic", "all", "facts"))
    ap.add_argument("--writer", default="")
    ap.add_argument("--skeptic", default="")
    ap.add_argument("--fresh", action="store_true")
    a = ap.parse_args()
    prog = W.progress_path()
    if a.fresh and prog.exists():
        prog.rename(prog.with_name(f"paragraph_progress.{time.strftime('%Y%m%d_%H%M%S')}.jsonl"))
    if prog.exists():
        say(f"saved answers on disk: {sum(1 for _ in open(prog, encoding='utf-8'))} ({prog.name})")
    dw, ds = R.defaults_here()
    wr, sk = a.writer or dw, a.skeptic or ds
    say(f"machine {machine.profile().key}, mode {W.mode_here()}, Writer {wr}, Skeptic {sk}")
    say("gathering the facts…")
    sheet = F.build()
    if a.phase == "facts":
        p = sheet.save_export(config.DIR_REPORTS)
        say(f"FACTS: {len(sheet.facts)} → {p} (and facts_latest.json)")
        return 0
    if a.phase in ("writer", "all"):
        t0 = time.monotonic()
        try:
            secs = W.write_all(sheet, wr, on_progress=say)
        finally:
            if wr.startswith("llamacpp:"):
                from pse_riman.llm import llamaserver
                llamaserver.stop()
        p = W.save(secs, sheet)
        say(f"WRITER DONE in {(time.monotonic() - t0) / 3600:.1f} h → {p} | {counts(secs)}")
    if a.phase in ("skeptic", "all"):
        src = W.latest_json()
        if src is None:
            say("no saved report — run the writer phase first")
            return 2
        secs = W.load_sections(src)
        say(f"the Skeptic reads {src.name}")
        t0 = time.monotonic()
        try:
            secs = W.skeptic_all(secs, sheet, sk, on_progress=say)
        finally:
            if sk.startswith("llamacpp:"):
                from pse_riman.llm import llamaserver
                llamaserver.stop()
        p = W.save(secs, sheet)
        say(f"SKEPTIC DONE in {(time.monotonic() - t0) / 3600:.1f} h → {p} | {counts(secs)}")
    say("DONE: " + str(config.DIR_REPORTS / "report_latest.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
