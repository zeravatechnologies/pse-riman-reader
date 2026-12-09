"""PSE RIMAN — the main window. Every long job runs in a Task; every step ends in a text."""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QFont, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QSplitter,
                               QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import config, settings as S
from ..core import journal as J
from .tasks import Task

SEV_COLOR = {"critical": "#c0392b", "bypass": "#d35400", "meta": "#8e44ad", "info": "#7f8c8d"}


def _btn(text, slot, tip=""):
    b = QPushButton(text)
    b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    return b


def _table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def _set_rows(t: QTableWidget, rows):
    t.setRowCount(0)
    for r in rows:
        i = t.rowCount()
        t.insertRow(i)
        for j, v in enumerate(r):
            it = QTableWidgetItem("" if v is None else str(v))
            if isinstance(v, (int, float)):
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t.setItem(i, j, it)
    t.resizeColumnsToContents()


def fmt(n):
    from ..report.writer import fmt as f
    return f(n)


class SourceViewer(QWidget):
    """Read-only view of one Lean file, scrolled to a line."""

    def __init__(self, module: str, line: int = 0):
        super().__init__()
        self.setWindowTitle(f"Source (read only): {module}")
        self.resize(1000, 700)
        lay = QVBoxLayout(self)
        ed = QPlainTextEdit()
        ed.setReadOnly(True)
        ed.setFont(QFont("Monospace", 10))
        p = config.LEAN_ROOT / "src" / (module.replace(".", "/") + ".lean")
        try:
            ed.setPlainText(p.read_text(encoding="utf-8", errors="replace"))
        except OSError as e:
            ed.setPlainText(str(e))
        lay.addWidget(QLabel(str(p)))
        lay.addWidget(ed)
        if line:
            blk = ed.document().findBlockByLineNumber(max(0, line - 1))
            cur = ed.textCursor()
            cur.setPosition(blk.position())
            ed.setTextCursor(cur)
            ed.centerCursor()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{config.APP_NAME} {config.VERSION} — reading the Lean formalization of RH")
        self.resize(1280, 860)
        self.tasks: dict[str, Task] = {}
        self._graph = None
        self._viewers = []
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.tabs = QTabWidget()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        self.log.setFont(QFont("Monospace", 9))
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tabs)
        split.addWidget(self.log)
        split.setSizes([680, 160])
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addWidget(self.status)
        lay.addWidget(split)
        self.setCentralWidget(central)
        for name, build in (("Start", self._tab_start), ("Overview", self._tab_overview),
                            ("Dependency tree", self._tab_tree), ("Suspicious", self._tab_suspect),
                            ("Lean", self._tab_lean), ("Cited", self._tab_cited),
                            ("Concept map", self._tab_map), ("Report", self._tab_report),
                            ("AI", self._tab_ai), ("PSE", self._tab_pse)):
            self.tabs.addTab(build(), name)
        shot = QAction("Screenshot", self)
        shot.setShortcut(QKeySequence("F12"))
        shot.triggered.connect(self.screenshot)
        self.addAction(shot)
        self.refresh_all()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(5000)

    # ------------------------------------------------------------------ util
    def say(self, msg: str):
        self.log.appendPlainText(f"{time.strftime('%H:%M:%S')}  {msg}")

    def run(self, key: str, fn, *args, done=None, **kw) -> Task | None:
        t = self.tasks.get(key)
        if t is not None and t.running():
            self.say(f"\"{key}\" is already running.")
            return None
        t = Task(fn, *args, **kw)
        t.progress.connect(self.say)
        t.failed.connect(lambda e, k=key: (self.say(f"[{k}] ERROR: {e.splitlines()[0]}"),
                                           QMessageBox.warning(self, f"{k}: error", e[:2000])))
        if done:
            t.done.connect(done)
        t.finished.connect(self.refresh_all)
        self.tasks[key] = t
        self.say(f"[{key}] starting…")
        return t.start()

    def screenshot(self):
        d = config.VAULT / "screenshots"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}_{self.tabs.tabText(self.tabs.currentIndex())}.png"
        self.grab().save(str(p))
        self.say(f"screenshot: {p}")

    def _tick(self):
        if any(t.running() for t in self.tasks.values()):
            self._status()

    def _status(self):
        from ..analysis import fetch
        st = fetch.status()
        from ..llm import roles as R
        parts = [f"Archive: {st['parts_have']}/{st['parts_total']} parts",
                 "unpacked ✓" if st["unpacked"] else "not unpacked",
                 "analysis ✓" if st["analysed"] else "analysis not done",
                 f"Writer: {R.describe(R.get_writer())}",
                 f"Skeptic: {R.describe(R.get_skeptic())}"]
        running = [k for k, t in self.tasks.items() if t.running()]
        if running:
            parts.append("running: " + ", ".join(running))
        self.status.setText("  ·  ".join(parts))

    def refresh_all(self):
        self._status()
        for fn in (self._refresh_start, self._refresh_overview, self._refresh_suspect,
                   self._refresh_lean, self._refresh_cited, self._refresh_map,
                   self._refresh_pse):
            try:
                fn()
            except Exception as e:                      # noqa: BLE001
                self.say(f"refresh: {type(e).__name__}: {e}")

    def _db(self):
        from ..analysis import scan
        return scan.connect() if config.ANALYSIS_DB.exists() else None

    # --------------------------------------------------------------- Start
    def _tab_start(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(
            "<b>Step by step.</b> Every step can be run on its own; \"All in order\" does "
            "everything not done yet. In these steps the Lean code is only READ — nothing is "
            "compiled or run (that is the Lean tab, in a sandbox)."))
        row = QHBoxLayout()
        row.addWidget(_btn("1. Download 14 parts + remark.pdf (239 MB)", self.do_fetch,
                           "from alpo.ge, through the Guardian; resumes an interrupted download"))
        row.addWidget(_btn("2. Check hashes", self.do_verify))
        row.addWidget(_btn("3. Unpack (≈1 GB)", self.do_unpack))
        row.addWidget(_btn("4. Analyse (static)", self.do_scan))
        row.addWidget(_btn("All in order", self.do_all))
        lay.addLayout(row)
        self.start_bar = QProgressBar()
        lay.addWidget(self.start_bar)
        self.start_text = QTextBrowser()
        self.start_text.setOpenExternalLinks(True)
        lay.addWidget(self.start_text)
        return w

    def _refresh_start(self):
        from ..analysis import fetch
        from ..lean import tools as T
        st = fetch.status()
        m = T.machine()
        lines = [f"<h3>State</h3><ul>"
                 f"<li>Archive parts: {st['parts_have']} / {st['parts_total']} "
                 f"({fmt(st['bytes'])} bytes)</li>"
                 f"<li>remark.pdf: {'yes' if st['remark'] else 'no'}</li>"
                 f"<li>Unpacked: {'yes' if st['unpacked'] else 'no'}</li>"
                 f"<li>Static analysis: {'done' if st['analysed'] else 'not done'}</li></ul>"
                 f"<h3>This machine</h3><p>{m['cpu']} · {m['threads']} threads · "
                 f"{fmt(m['ram_mb'])} MB RAM · disk {m['disk']} · free {m['free_disk_gb']} GB · "
                 f"AVX2: {'yes' if m['avx2'] else 'NO'}</p>"
                 f"<p>Data folder: <code>{config.HOME}</code></p>"]
        texts = config.DIR_TEXTS
        if texts.exists():
            lines.append("<h3>Step texts</h3>")
            for p in sorted(texts.glob("step_*.md")):
                lines.append(f"<p>{p.read_text()}</p>")
        self.start_text.setHtml("".join(lines))

    def _step_text(self, step: str):
        from ..report import facts as F, writer as W
        s = F.build(include_queue=False)
        t = W.step_text(step, s)
        config.DIR_TEXTS.mkdir(parents=True, exist_ok=True)
        (config.DIR_TEXTS / f"step_{step}.md").write_text(t)
        return t

    def do_fetch(self):
        from ..analysis import fetch

        def job(say, cancel):
            last = [0.0]

            def prog(name, got, tot):
                if time.time() - last[0] > 1.5:
                    last[0] = time.time()
                    say(f"{name}: {fmt(got)} / {fmt(tot)} B")
            r = fetch.fetch_all(on_progress=prog, cancel=cancel)
            say(f"archive hash: {'MATCHES' if r['archive_ok'] else 'DOES NOT MATCH'}")
            self._step_text("download")
            return r
        self.run("download", job)

    def do_verify(self):
        from ..analysis import fetch
        self.run("hashes", lambda say, cancel: (lambda r: (say(json.dumps(r)), r)[1])(fetch.verify()))

    def do_unpack(self):
        from ..analysis import fetch
        self.run("unpack", lambda say, cancel: fetch.unpack(
            on_progress=lambda d, t: say(f"unpacked {fmt(d)} / {fmt(t)} B"), cancel=cancel))

    def do_scan(self):
        from ..analysis import scan

        def job(say, cancel):
            last = [0]

            def prog(d, t):
                if d - last[0] >= 10000 or d == t:
                    last[0] = d
                    say(f"analysis: {fmt(d)} / {fmt(t)} files")
            m = scan.run(progress=prog, cancel=cancel.is_set)
            from ..pse import path as PATH, measure as M
            for a in ("counter", "auditor", "cartographer"):
                PATH.work(a, [M.Action("static analysis", "f", checked=True)])
            self._graph = None
            say(self._step_text("scan"))
            return m
        self.run("analysis", job)

    def do_all(self):
        from ..analysis import fetch

        def job(say, cancel):
            st = fetch.status()
            if st["parts_have"] < st["parts_total"] or not st["remark"]:
                say("downloading…")
                fetch.fetch_all(cancel=cancel)
                self._step_text("download")
            if not fetch.verify()["archive_ok"]:
                raise RuntimeError("the archive hash does not match — stopping")
            if not st["unpacked"]:
                say("unpacking…")
                fetch.unpack(cancel=cancel)
            if not config.ANALYSIS_DB.exists():
                from ..analysis import scan
                say("static analysis…")
                scan.run(cancel=cancel.is_set)
                self._step_text("scan")
            return "done"
        self.run("all in order", job)

    # ------------------------------------------------------------ Overview
    def _tab_overview(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_btn("Refresh overview", self._refresh_overview))
        self.ov = QTextBrowser()
        self.ov.setOpenExternalLinks(True)
        lay.addWidget(self.ov)
        return w

    def _refresh_overview(self):
        if not config.ANALYSIS_DB.exists():
            self.ov.setMarkdown("The static analysis has not been done yet — see the **Start** tab.")
            return
        from ..report import facts as F, writer as W
        s = F.build(include_lean=True, include_queue=False)
        md = "\n\n".join(fn(s) for _, fn in W.SECTIONS[:5])
        self.ov.setMarkdown(md)

    # ---------------------------------------------------------------- Tree
    def _tab_tree(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        left = QVBoxLayout()
        self.tree_search = QLineEdit()
        self.tree_search.setPlaceholderText("Find a module (part of its name) and press Enter…")
        self.tree_search.returnPressed.connect(self._tree_find)
        left.addWidget(self.tree_search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["module", "lines", "imports", "imported by"])
        self.tree.setColumnWidth(0, 560)
        self.tree.itemExpanded.connect(self._tree_expand)
        self.tree.itemSelectionChanged.connect(self._tree_select)
        self.tree.itemDoubleClicked.connect(lambda it, c: self._open_src(it.data(0, Qt.UserRole)))
        left.addWidget(self.tree)
        left.addWidget(_btn("Load the tree from Main.lean", self._tree_load))
        lay.addLayout(left, 3)
        self.tree_info = QTextBrowser()
        lay.addWidget(self.tree_info, 2)
        return w

    def graph(self):
        if self._graph is None and config.ANALYSIS_DB.exists():
            from ..analysis import graph as G
            db = self._db()
            self._graph = G.Graph(db)
            self._lines = dict(db.execute("SELECT module, lines FROM files"))
        return self._graph

    def _tree_item(self, m):
        g = self.graph()
        it = QTreeWidgetItem([m, fmt(self._lines.get(m, 0)), str(len(g.out.get(m, ()))),
                              str(len(g.inn.get(m, ())))])
        it.setData(0, Qt.UserRole, m)
        if g.out.get(m):
            it.addChild(QTreeWidgetItem(["…"]))
        return it

    def _tree_load(self):
        if self.graph() is None:
            self.say("run the static analysis first")
            return
        self.tree.clear()
        self.tree.addTopLevelItem(self._tree_item("Main"))

    def _tree_expand(self, it):
        if it.childCount() == 1 and it.child(0).text(0) == "…":
            it.takeChild(0)
            for d in sorted(self.graph().out.get(it.data(0, Qt.UserRole), ())):
                it.addChild(self._tree_item(d))

    def _tree_select(self):
        its = self.tree.selectedItems()
        if not its:
            return
        m = its[0].data(0, Qt.UserRole)
        if not m:
            return
        g = self.graph()
        db = self._db()
        decls = db.execute("SELECT kind, count(*) FROM decls WHERE module=? GROUP BY kind", (m,)).fetchall()
        finds = db.execute("SELECT rule, line, snippet FROM findings WHERE module=? AND rule!='maxHeartbeats' "
                           "LIMIT 30", (m,)).fetchall()
        path = g.path("Main", m) or []
        html = [f"<h3>{m}</h3><p>lines: {fmt(self._lines.get(m, 0))}</p>",
                "<p><b>declarations:</b> " + ", ".join(f"{k}: {n}" for k, n in decls) + "</p>",
                f"<p><b>path from Main.lean</b> ({len(path) - 1} steps):<br>" +
                "<br>→ ".join(path[:40]) + "</p>"]
        if finds:
            html.append("<p><b>flagged places:</b><br>" + "<br>".join(
                f"{r} · line {ln}: <code>{sn[:120]}</code>" for r, ln, sn in finds) + "</p>")
        html.append("<p><i>Double-click a module to open its source (read only).</i></p>")
        self.tree_info.setHtml("".join(html))

    def _tree_find(self):
        q = self.tree_search.text().strip()
        if not q or self.graph() is None:
            return
        hits = sorted(m for m in self.graph().modules if q.lower() in m.lower())[:300]
        self.tree.clear()
        for m in hits:
            self.tree.addTopLevelItem(self._tree_item(m))
        self.say(f"search \"{q}\": {len(hits)} modules (at most 300 shown)")

    def _open_src(self, module, line=0):
        if not module:
            return
        v = SourceViewer(module, line)
        self._viewers.append(v)
        v.show()

    # ---------------------------------------------------------- Suspicious
    def _tab_suspect(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        self.rules_t = _table(["rule", "severity", "occurrences", "files", "what it is"])
        self.rules_t.itemSelectionChanged.connect(self._suspect_select)
        lay.addWidget(self.rules_t, 2)
        right = QVBoxLayout()
        self.occ_t = _table(["module", "line", "text"])
        self.occ_t.itemDoubleClicked.connect(
            lambda it: self._open_src(self.occ_t.item(it.row(), 0).text(),
                                      int(self.occ_t.item(it.row(), 1).text())))
        right.addWidget(QLabel("Places (double-click opens the source at that line; at most 500):"))
        right.addWidget(self.occ_t)
        self.suspect_note = QLabel()
        self.suspect_note.setWordWrap(True)
        right.addWidget(self.suspect_note)
        lay.addLayout(right, 3)
        return w

    def _refresh_suspect(self):
        db = self._db()
        if db is None:
            return
        from ..analysis import scan
        counts = {r: (n, m) for r, n, m in db.execute(
            "SELECT rule, count(*), count(DISTINCT module) FROM findings GROUP BY rule")}
        rows = []
        order = {"critical": 0, "bypass": 1, "meta": 2, "info": 3}
        for r in sorted(scan.RULES, key=lambda r: order[r.severity]):
            n, m = counts.get(r.rid, (0, 0))
            rows.append([r.rid, r.severity, n, m, r.en])
        _set_rows(self.rules_t, rows)
        for i, r in enumerate(rows):
            self.rules_t.item(i, 1).setForeground(Qt.GlobalColor.white)
            self.rules_t.item(i, 1).setBackground(_qcolor(SEV_COLOR[r[1]]))
        self.suspect_note.setText(
            "Critical = would void a proof if it were accepted. Bypass = skips some check, "
            "but the kernel remains the judge. Meta = code that runs at compile time. "
            "This is a text search: it says WHERE to look, it proves nothing.")

    def _suspect_select(self):
        its = self.rules_t.selectedItems()
        if not its:
            return
        rid = self.rules_t.item(its[0].row(), 0).text()
        rows = self._db().execute("SELECT module, line, snippet FROM findings WHERE rule=? LIMIT 500",
                                  (rid,)).fetchall()
        _set_rows(self.occ_t, rows)

    # ------------------------------------------------------------------ Lean
    def _tab_lean(self):
        from ..lean import levels as LV
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(
            "Everything that compiles or loads the author's code runs in a <b>sandbox</b> "
            "(bubblewrap: no network, a read-only system, it writes only into its own folder). "
            "Downloads run outside the sandbox, but compile nothing."))
        r0 = QHBoxLayout()
        r0.addWidget(_btn("Install Lean (elan + v4.33.1 + v4.36.0, ~1–2 GB)", self.lean_install,
                          "into tools/elan inside the PSE RIMAN folder; nothing system-wide"))
        r0.addStretch(1)
        lay.addLayout(r0)
        self.lean_lbl = {}
        for lvl, title, what in (
                (1, "Level 1 — the statement", "Statements.lean (the author's, byte for byte) + our "
                 "Check.lean, with Mathlib only. Shows that the statement means what Mathlib says."),):
            g = QGroupBox(title)
            gl = QVBoxLayout(g)
            gl.addWidget(QLabel(what + "<br><b>Downloads:</b> " + "; ".join(
                f"{a} ({b}, {c})" for a, b, c in LV.DOWNLOADS[lvl])))
            row = QHBoxLayout()
            row.addWidget(_btn("Download", lambda _=False, l=lvl: self.lean_fetch(l)))
            row.addWidget(_btn("Run the check (sandbox)", lambda _=False, l=lvl: self.lean_check(l)))
            row.addWidget(_btn("Stop", lambda _=False, l=lvl: self._stop(f"lean{l}")))
            gl.addLayout(row)
            lb = QLabel()
            lb.setWordWrap(True)
            lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
            gl.addWidget(lb)
            self.lean_lbl[lvl] = lb
            lay.addWidget(g)
        g = QGroupBox("Levels 2 and 3 — available on request")
        gl = QVBoxLayout(g)
        note = QLabel(LV.ON_REQUEST)
        note.setWordWrap(True)
        gl.addWidget(note)
        row = QHBoxLayout()
        for text in ("Level 2 — axioms", "Level 3 — kernel re-check of every module"):
            row.addWidget(_btn(text, self.levels_on_request))
        row.addStretch(1)
        gl.addLayout(row)
        lay.addWidget(g)
        lay.addStretch(1)
        return w

    def levels_on_request(self):
        from ..lean import levels as LV
        QMessageBox.information(self, "Available on request", LV.ON_REQUEST)

    def lean_install(self):
        from ..lean import tools as T
        if QMessageBox.question(self, "Lean", "Download elan (from GitHub) and Lean v4.33.1 and "
                                "v4.36.0 (~1–2 GB) into the folder tools/elan?") != QMessageBox.Yes:
            return

        def job(say, cancel):
            rs = T.install_lean(on_line=say, cancel=cancel)
            bad = [r for r in rs if not r.ok]
            if bad:
                raise RuntimeError(bad[-1].out[-800:])
            return "Lean installed"
        self.run("lean-install", job, done=self.say)

    def _stop(self, key):
        t = self.tasks.get(key)
        if t and t.running():
            t.stop()
            self.say(f"[{key}] stopping…")

    def _refresh_lean(self):
        from ..lean import levels as LV, tools as T
        for lvl, lb in self.lean_lbl.items():
            r = LV.latest(lvl)
            have = T.have(T.LEAN_PROJECT)
            txt = "" if have else "<b>Lean v4.33.1 is not installed</b> (tools/elan). "
            if r:
                run = r["run"]
                txt += (f"Last run: {run['started']} · {'PASSED' if r.get('ok') else 'DID NOT PASS'}"
                        f" · {run['seconds']} s · peak {run['peak_rss_mb']} MB RAM")
                if run.get("killed"):
                    txt += f"<br>stopped: {run['killed']}"
                p = config.DIR_TEXTS / f"step_level{lvl}.md"
                if p.exists():
                    txt += "<br><br>" + p.read_text()
            else:
                txt += "Not run yet."
            lb.setText(txt)

    def _confirm_downloads(self, lvl) -> bool:
        from ..lean import levels as LV
        lst = "\n".join(f"• {a}\n   from {b}, {c}" for a, b, c in LV.DOWNLOADS[lvl])
        return QMessageBox.question(
            self, f"Level {lvl}: download",
            f"This will download:\n\n{lst}\n\nContinue?") == QMessageBox.Yes

    def lean_fetch(self, lvl):
        from ..lean import levels as LV
        if not self._confirm_downloads(lvl):
            return

        def job(say, cancel):
            rs = LV.fetch_level1(on_line=say, cancel=cancel)
            bad = [r for r in rs if not r.ok]
            if bad:
                raise RuntimeError(f"{bad[-1].as_dict()['cmd']}: {bad[-1].killed or bad[-1].out[-800:]}")
            return "downloaded"
        self.run(f"lean{lvl}", job)

    def lean_check(self, lvl):
        from ..lean import levels as LV

        def job(say, cancel):
            r = LV.check_level1(on_line=say, cancel=cancel)
            LV.save_result(r)
            say(self._step_text(f"level{lvl}"))
            return r
        self.run(f"lean{lvl}", job)

    # --------------------------------------------------------------- Cited
    def _tab_cited(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_btn("Refresh (read the published pages again)", self.cited_refresh))
        self.cited_t = _table(["check", "state", "source"])
        lay.addWidget(self.cited_t)
        self.cited_txt = QTextBrowser()
        self.cited_txt.setOpenExternalLinks(True)
        lay.addWidget(self.cited_txt)
        return w

    def _refresh_cited(self):
        from ..analysis import cited, published as PUB
        _set_rows(self.cited_t, [[t, st, src[1]] for _, t, src, st in PUB.CITED_CHECKS])
        out = []
        for key in cited.PAGES:
            m = cited.latest(key)
            if m:
                out.append(f"<p><b>{key}</b>: saved {m['fetched']}, sha256 {m['sha256'][:16]}… "
                           f"{'— CHANGED since the last snapshot' if m.get('changed') else ''}</p>")
        out.append("<p>These checks need 50–100 GB of RAM or cloud machines; this application "
                   "cites them, with the date and the hash of the page snapshot.</p>")
        self.cited_txt.setHtml("".join(out))

    def cited_refresh(self):
        from ..analysis import cited

        def job(say, cancel):
            r = cited.refresh()
            for k, v in r.items():
                say(f"{k}: {'changed' if v['changed'] else 'same'}; " + " | ".join(v["diff"][:8]))
            return r
        self.run("cited", job)

    # --------------------------------------------------------- Concept map
    def _tab_map(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        self.map_t = _table(["notion", "steps in the note", "files", "declarations", "mostly in"])
        self.map_t.itemSelectionChanged.connect(self._map_select)
        lay.addWidget(self.map_t, 3)
        self.map_info = QTextBrowser()
        lay.addWidget(self.map_info, 2)
        return w

    def _refresh_map(self):
        db = self._db()
        if db is None:
            return
        from ..analysis import concepts as C
        self._concepts = C.run(db)
        _set_rows(self.map_t, [[c["en"], ", ".join(map(str, c["steps"])), c["modules"], c["decls"],
                                ", ".join(w for w, _ in c["where"][:2])] for c in self._concepts])

    def _map_select(self):
        its = self.map_t.selectedItems()
        if not its:
            return
        c = self._concepts[its[0].row()]
        self.map_info.setHtml(
            f"<h3>{c['en']}</h3><p>Steps of the note: {', '.join(map(str, c['steps']))}</p>"
            "<p><b>Example theorems:</b><br>" +
            "<br>".join(f"{n} <small>({m})</small>" for m, n in c["sample_theorems"]) +
            "</p><p><i>[OURS, not reviewed] The link is by name, not by content.</i></p>")

    # -------------------------------------------------------------- Report
    def _tab_report(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.rep_noai = QCheckBox("without AI (templates only)")
        row.addWidget(self.rep_noai)
        row.addWidget(_btn("Write the report", self.report_write,
                           "First the Writer writes every section (and that is saved), then the Skeptic reads each."))
        row.addWidget(_btn("Skeptic only", self.report_skeptic,
                           "The Skeptic on the last saved report; the Writer is not called. "
                           "Sections this Skeptic has already answered are skipped."))
        row.addWidget(_btn("Stop", lambda: self._stop("report")))
        row.addWidget(_btn("Lift the →∞ pause", self.report_resume,
                           "The \"→ ∞\" guard pauses the models when the machine slows down; only the operator lifts it."))
        row.addWidget(_btn("Export PDF…", lambda: self.report_export("pdf")))
        row.addWidget(_btn("Export DOCX…", lambda: self.report_export("docx")))
        row.addWidget(_btn("Open folder", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(config.DIR_REPORTS)))))
        lay.addLayout(row)
        row = QHBoxLayout()
        self.rep_full = QCheckBox("The Skeptic sees all facts (slower)")
        self.rep_full.setToolTip(
            "Off: the Skeptic gets the part of the facts tied to the section and knows it is only a part.\n"
            "On: it gets the whole list, always the same and at the start, so a local server\n"
            "can read it once for the whole report. The Gate for the Skeptic works in both cases.")
        from ..report import skeptic as SK
        self.rep_full.setChecked(bool(S.get(SK.FULL_KEY, False)))
        self.rep_full.toggled.connect(self._report_full_toggled)
        row.addWidget(self.rep_full)
        self.rep_est = QLabel()
        self.rep_est.setWordWrap(True)
        row.addWidget(self.rep_est, 1)
        self._report_estimate()
        lay.addLayout(row)
        self.rep = QTextBrowser()
        self.rep.setOpenExternalLinks(True)
        lay.addWidget(self.rep)
        p = config.DIR_REPORTS / "report_latest.md"
        if p.exists():
            self.rep.setMarkdown(p.read_text())
        return w

    def report_write(self):
        from ..llm import roles as R
        from ..report import facts as F, writer as W
        noai = self.rep_noai.isChecked()
        wr = R.NONE if noai else R.get_writer()
        sk = R.NONE if noai else R.get_skeptic()

        def job(say, cancel):
            say("gathering the facts…")
            s = F.build()

            def written(secs):
                say(f"the Writer is done, saved: {W.save(secs, s).name} — now the Skeptic")
            secs = W.build_report(s, wr, sk, on_progress=say, cancel=cancel, on_written=written)
            p = W.save(secs, s)
            return p
        t = self.run("report", job, done=lambda p: (self.rep.setMarkdown(Path(p).read_text()),
                                                      self.say(f"report: {p}")))

    def report_skeptic(self):
        from ..llm import roles as R
        from ..report import facts as F, writer as W
        src = W.latest_json()
        if src is None:
            self.say("no saved report — first \"Write the report\"")
            return
        sk = R.get_skeptic()

        def job(say, cancel):
            say(f"the Skeptic on {src.name}; gathering the facts…")
            s = F.build()
            secs = W.skeptic_all(W.load_sections(src), s, sk, on_progress=say, cancel=cancel,
                                 only_missing=True)
            return W.save(secs, s)
        self.run("report", job, done=lambda p: (self.rep.setMarkdown(Path(p).read_text()),
                                                  self.say(f"report: {p}")))

    def _report_full_toggled(self, on: bool):
        from ..report import skeptic as SK
        S.set_(SK.FULL_KEY, bool(on))
        self._report_estimate()
        self.say("the Skeptic sees " + ("ALL facts" if on else "part of the facts (default)"))

    def _report_estimate(self):
        from ..llm import roles as R
        from ..report import skeptic as SK, writer as W
        try:
            e = SK.estimate(None, len(W.SECTIONS), R.get_skeptic())
            self.rep_est.setText(SK.estimate_text(e))
        except Exception as ex:                       # noqa: BLE001 — a label must not break the tab
            self.rep_est.setText(f"no estimate available: {ex}")

    def report_resume(self):
        from ..llm import limits as L
        from ..core import journal as J
        if not L.paused():
            self.say("the \"→ ∞\" pause is not active")
            return
        st = L.pause_state()
        L.resume()
        J.log(J.SYSTEM, "operator", {"event": "pause_lifted", "metric": st.get("metric"),
                                     "value": st.get("value"), "L": st.get("L")})
        self.say(f"pause lifted (was: {st.get('metric')}={st.get('value', 0):.3g} > L={st.get('L', 0):.3g})")

    def report_export(self, kind):
        src = config.DIR_REPORTS / "report_latest.md"
        if not src.exists():
            self.say("write the report first")
            return
        f, _ = QFileDialog.getSaveFileName(self, "Save", str(Path.home() / f"PSE-RIMAN-report.{kind}"))
        if not f:
            return
        from ..report import export as X
        (X.to_pdf if kind == "pdf" else X.to_docx)(src.read_text(), Path(f))
        self.say(f"exported: {f}")

    # -------------------------------------------------------------------- AI
    def _tab_ai(self):
        from ..llm import providers as P
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("Roles")
        form = QFormLayout(g)
        self.ai_writer = QComboBox()
        self.ai_skeptic = QComboBox()
        self.ai_writer.setEditable(True)
        self.ai_skeptic.setEditable(True)
        form.addRow("Writer (writes the text):", self.ai_writer)
        form.addRow("Skeptic (attacks the text; must be a different model):", self.ai_skeptic)
        row = QHBoxLayout()
        row.addWidget(_btn("Save roles", self.ai_save))
        row.addWidget(_btn("Refresh list", self._fill_ai))
        row.addWidget(_btn("Try the Writer", lambda: self.ai_test("writer")))
        row.addWidget(_btn("Try the Skeptic", lambda: self.ai_test("skeptic")))
        form.addRow(row)
        self.ai_note = QLabel()
        self.ai_note.setWordWrap(True)
        form.addRow(self.ai_note)
        lay.addWidget(g)
        g2 = QGroupBox("Local models")
        l2 = QVBoxLayout(g2)
        l2.addWidget(QLabel(f"GGUF files from <code>{config.DIR_MODELS}</code>. If llama-cpp does not "
                            "work on this processor (old processors without AVX2), the same file works through Ollama."))
        r2 = QHBoxLayout()
        r2.addWidget(_btn("Check llama-cpp on this processor", self.ai_probe))
        r2.addWidget(_btn("Import GGUF into Ollama…", self.ai_ollama))
        l2.addLayout(r2)
        lay.addWidget(g2)
        g3 = QGroupBox("Online provider keys (kept in ~/.config/pse-riman/secrets.json, 0600; "
                       "sent only to their own provider's host)")
        l3 = QFormLayout(g3)
        self.key_edits = {}
        for name, pr in P.all_presets().items():
            e = QLineEdit()
            e.setEchoMode(QLineEdit.Password)
            from ..guardian import secrets as SEC
            e.setPlaceholderText("set ✓" if SEC.store().has(pr.key_name) else pr.key_name)
            self.key_edits[pr.key_name] = e
            l3.addRow(f"{pr.label}:", e)
        l3.addRow(_btn("Save keys", self.ai_keys))
        lay.addWidget(g3)
        lay.addStretch(1)
        self._fill_ai()
        return w

    def _fill_ai(self):
        from ..llm import roles as R
        opts = R.options()
        for cb, cur in ((self.ai_writer, R.get_writer()), (self.ai_skeptic, R.get_skeptic())):
            cb.clear()
            for spec, label in opts:
                cb.addItem(label, spec)
            i = cb.findData(cur)
            if i < 0:
                cb.addItem(R.describe(cur), cur)
                i = cb.count() - 1
            cb.setCurrentIndex(i)
        self.ai_note.setText(
            f"Default: Writer = {R.describe(R.default_writer_here())}; Skeptic = "
            f"{R.describe(R.default_skeptic_here())}. Every number in the Writer's text must exist in "
            "the facts — the Gate removes sentences with an invented number.")

    def _spec(self, cb):
        d = cb.currentData()
        txt = cb.currentText().strip()
        return d if d and cb.itemText(cb.currentIndex()) == txt else txt

    def ai_save(self):
        from ..llm import roles as R
        try:
            R.set_roles(self._spec(self.ai_writer), self._spec(self.ai_skeptic))
            self.say("roles saved")
        except ValueError as e:
            QMessageBox.warning(self, "AI", str(e))
        self._status()

    def ai_test(self, role):
        from ..llm import roles as R
        spec = R.get_writer() if role == "writer" else R.get_skeptic()

        def job(say, cancel):
            c = R.call(role, spec, "Answer in one short sentence in English.",
                       "Say in one sentence what the Riemann zeta function is.", max_tokens=600, cancel=cancel)
            return f"{R.describe(spec)}: {c.text or c.error} ({c.seconds:.0f} s)"
        self.run(f"try {role}", job, done=self.say)

    def ai_probe(self):
        from ..llm import roles as R
        self.run("llama-probe", lambda say, cancel: str(R.llama_ok()), done=self.say)

    def ai_ollama(self):
        from ..llm import roles as R
        f, _ = QFileDialog.getOpenFileName(self, "GGUF file", str(config.DIR_MODELS), "*.gguf")
        if f:
            self.run("ollama import", lambda say, cancel: R.import_gguf_to_ollama(Path(f), on_line=say),
                     done=lambda n: (self.say(f"in Ollama as: {n}"), self._fill_ai()))

    def ai_keys(self):
        from ..guardian import secrets as SEC
        n = 0
        for name, e in self.key_edits.items():
            v = e.text().strip()
            if v:
                SEC.store().set(name, v)
                e.clear()
                e.setPlaceholderText("set ✓")
                n += 1
        self.say(f"keys saved: {n}")

    # ------------------------------------------------------------------- PSE
    def _tab_pse(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Every agent is a PSE unit (mission, boundary, organelle, θ). "
                             "SHARED_LIB measures them; the Doctor examines them; measures come to you."))
        self.units_t = _table(["unit", "θ", "moves", "state", "mission"])
        lay.addWidget(self.units_t)
        lay.addWidget(QLabel("<b>Waiting for your decision</b>"))
        self.dec_t = _table(["id", "kind", "title", "proposed by"])
        lay.addWidget(self.dec_t)
        row = QHBoxLayout()
        row.addWidget(_btn("Approve selected", lambda: self.decide(True)))
        row.addWidget(_btn("Reject selected", lambda: self.decide(False)))
        row.addWidget(_btn("Refresh", self._refresh_pse))
        lay.addLayout(row)
        lay.addWidget(QLabel("<b>Journal</b> (last 200 entries; the hash chain is checked at start)"))
        self.journal_v = QPlainTextEdit()
        self.journal_v.setReadOnly(True)
        self.journal_v.setFont(QFont("Monospace", 9))
        lay.addWidget(self.journal_v)
        return w

    def _refresh_pse(self):
        from ..shared_lib.pse_registry import pse
        from ..shared_lib.store import store
        from ..pse import agents as AG
        rows = []
        for key in AG.AGENTS:
            try:
                u = pse().unit(key)
                rows.append([f"{AG.LABELS.get(key, key)} ({u.unit_id})", round(u.theta.current, 2),
                             len(u.theta.series), "frozen" if u.frozen else ("alive" if u.alive else "dead"),
                             u.core.mission.outcome])
            except Exception as e:                      # noqa: BLE001
                rows.append([key, "", "", f"error: {e}", ""])
        _set_rows(self.units_t, rows)
        _set_rows(self.dec_t, [[d["id"], d["kind"], d["title"], d["proposer"]]
                               for d in store().open_items()])
        tail = J.journal().tail(200)
        self.journal_v.setPlainText("\n".join(
            f"{time.strftime('%m-%d %H:%M:%S', time.localtime(e.get('ts', 0)))} {e.get('kind')} "
            f"{e.get('actor')} {e.get('verdict', '')} {json.dumps(e.get('payload', {}), ensure_ascii=False)[:160]}"
            for e in tail))

    def decide(self, ok):
        from ..shared_lib.store import store
        its = self.dec_t.selectedItems()
        if not its:
            return
        did = self.dec_t.item(its[0].row(), 0).text()
        store().decide(did, ok, "operator")
        self._refresh_pse()


def _qcolor(hexs):
    from PySide6.QtGui import QColor
    return QColor(hexs)
