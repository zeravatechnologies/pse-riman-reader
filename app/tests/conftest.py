import os, sys, tempfile, pathlib
_T = tempfile.mkdtemp(prefix="pseriman-test-")
os.environ["PSE_RIMAN_HOME"] = _T
os.environ["XDG_CONFIG_HOME"] = os.path.join(_T, "cfg")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _own_progress_file(tmp_path, monkeypatch):
    """Saved paragraph answers (writer.progress_path) must not leak between tests."""
    from pse_riman.report import writer as W
    monkeypatch.setattr(W, "progress_path", lambda: tmp_path / "napredak_pasusa.jsonl")
