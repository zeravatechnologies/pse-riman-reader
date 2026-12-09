"""PSE RIMAN — entry point. `--selftest` checks the installation without a window."""
from __future__ import annotations

import sys


def selftest() -> int:
    from pse_riman import config
    config.ensure_vault()
    ok = True

    def line(name, good, note=""):
        nonlocal ok
        ok &= bool(good)
        print(f"[{'OK' if good else '!!'}] {name} {note}")

    from pse_riman.core import journal as J
    line("journal (hash chain)", J.journal().verify_chain()[0])
    from pse_riman.guardian.egress import egress, EgressBlocked
    try:
        egress().get("https://example.com/")
        line("Guardian blocks an unknown host", False)
    except EgressBlocked:
        line("Guardian blocks an unknown host", True)
    from pse_riman.shared_lib.pse_registry import pse
    line("PSE units", pse().unit("writer").alive)
    from pse_riman.analysis import fetch
    st = fetch.status()
    line("archive", True, f"{st['parts_have']}/{st['parts_total']} parts, unpacked: {st['unpacked']}")
    from pse_riman.lean import tools as T
    line("bubblewrap", T.have_bwrap())
    line("Lean v4.33.1", True, "installed" if T.have(T.LEAN_PROJECT) else "not installed (Lean tab)")
    from pse_riman.report import writer as W
    line("the Gate catches an invented number", not W.numbers_in("has 123,456 files") <= {"5"})
    import PySide6
    line("PySide6", True, PySide6.__version__)
    return 0 if ok else 1


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[1] == "--llama-probe":     # child process (packaged app)
        import llama_cpp
        m = llama_cpp.Llama(model_path=sys.argv[2], n_ctx=64, n_threads=1, verbose=False)
        m("1", max_tokens=1)
        return 0
    if "--selftest" in sys.argv:
        return selftest()
    from PySide6.QtWidgets import QApplication
    from pse_riman import config
    config.ensure_vault()
    from pse_riman.core import journal as J
    J.log(J.SYSTEM, "app", {"event": "start", "version": config.VERSION})
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    from pse_riman.gui.main_window import MainWindow
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
