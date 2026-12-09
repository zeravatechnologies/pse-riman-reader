"""Long jobs off the GUI thread: Task(fn, ...) with progress/done/failed signals.
`fn` receives `say(str)` and `cancel` (threading.Event) as keyword arguments."""
from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QObject, QThread, Signal


class _Worker(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.cancel = threading.Event()

    def run(self):
        try:
            res = self.fn(*self.args, say=self.progress.emit, cancel=self.cancel, **self.kwargs)
            self.done.emit(res)
        except Exception as e:                          # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}\n\n{traceback.format_exc()[-1500:]}")


class Task(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)
    finished = Signal()

    _live: set = set()

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.thread = QThread()
        self.worker = _Worker(fn, args, kwargs)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.progress)
        self.worker.done.connect(self.done)
        self.worker.failed.connect(self.failed)
        self.worker.done.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.thread.finished.connect(self._end)

    def start(self) -> "Task":
        Task._live.add(self)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.worker.cancel.set()

    def running(self) -> bool:
        return self.thread.isRunning()

    def _end(self):
        self.finished.emit()
        Task._live.discard(self)
