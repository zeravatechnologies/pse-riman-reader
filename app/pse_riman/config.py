"""
PSE RIMAN — single source of truth for paths, constants and profile.

Layout of the HOME folder (default ~/Desktop/PSE RIMAN, override PSE_RIMAN_HOME):

  data/download/   the 14 archive parts + remark.pdf (as fetched)
  data/src/        the unpacked archive (lean/…) — READ ONLY for the analyzer
  models/          local GGUF models
  tools/elan/      Lean toolchains (elan), never system-wide
  work/            Lean work dirs (sandboxed builds, caches, exports)
  vault/           everything the app produces: analysis.db, cards, texts,
                   reports; vault/.state = journal, pins, baselines

Secrets live OUTSIDE the home folder, in ~/.config/pse-riman/ (0600).

Constants of the PSE kernel are copied from pse-riemann (config.py), which
lifted them from the PSE master architecture §0 and §10.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "PSE RIMAN"
APP_SLUG = "pse-riman"
VERSION = "0.1.5"

APP_DIR = Path(__file__).resolve().parent          # .../app/pse_riman
APP_ROOT = APP_DIR.parent                          # .../app


def _env_path(var: str, default: Path) -> Path:
    v = os.environ.get(var)
    return Path(v).expanduser().resolve() if v else default


def is_packaged() -> bool:
    return bool(getattr(sys, "frozen", False)) or (APP_ROOT / ".packaged").exists()


def _desktop() -> Path:
    try:
        import subprocess
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True,
                             text=True, timeout=3).stdout.strip()
        if out and Path(out).is_dir() and Path(out) != Path.home():
            return Path(out)
    except Exception:                                   # noqa: BLE001
        pass
    return Path.home() / "Desktop"


def _default_home() -> Path:
    # A checkout lives in <HOME>/app/pse_riman → HOME is two levels up.
    if not is_packaged() and (APP_ROOT.parent / "app").is_dir():
        return APP_ROOT.parent
    return _desktop() / "PSE RIMAN"


HOME = _env_path("PSE_RIMAN_HOME", _default_home())

DIR_DATA = HOME / "data"
DIR_DOWNLOAD = DIR_DATA / "download"
DIR_SRC = DIR_DATA / "src"
LEAN_ROOT = DIR_SRC / "lean"                       # the archive's lean/ directory
DIR_MODELS = _env_path("PSE_RIMAN_MODELS", HOME / "models")
DIR_TOOLS = HOME / "tools"
ELAN_HOME = DIR_TOOLS / "elan"
DIR_WORK = HOME / "work"

VAULT = HOME / "vault"
DIR_KNOWLEDGE = VAULT / "knowledge"
DIR_SPECULATION = VAULT / "speculation"
DIR_SOURCES = VAULT / "sources"
DIR_NOTES = VAULT / "notes"
DIR_DAILY = VAULT / "daily"
DIR_LAB = VAULT / "lab"
DIR_METHODS = VAULT / "methods"
DIR_TEXTS = VAULT / "texts"                        # the step texts, one per step
DIR_REPORTS = VAULT / "reports"
DIR_CITED = VAULT / "cited"                        # snapshots of cited pages
DIR_STATE = VAULT / ".state"
VAULT_DIRS = [DIR_KNOWLEDGE, DIR_SPECULATION, DIR_SOURCES, DIR_NOTES, DIR_DAILY,
              DIR_LAB, DIR_METHODS, DIR_TEXTS, DIR_REPORTS, DIR_CITED, DIR_STATE]

JOURNAL_DB = DIR_STATE / "journal.db"
ANALYSIS_DB = VAULT / "analysis.db"
SHARED_LIB_DB = DIR_STATE / "shared_lib.db"
BASELINE_DB = DIR_STATE / "guardian_baselines.json"
PIN_STORE = DIR_STATE / "tls_pins.json"

if sys.platform.startswith("win"):
    CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_SLUG
else:
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME",
                                     Path.home() / ".config")).expanduser() / APP_SLUG
SECRETS_FILE = CONFIG_DIR / "secrets.json"
SETTINGS_FILE = CONFIG_DIR / "settings.json"

# --------------------------------------------------------------------------- #
# The object of study — published facts about the archive (CITED, with source)
# --------------------------------------------------------------------------- #
ARCHIVE_PARTS = [f"lean.tar.gz.part{i:02d}" for i in range(1, 15)]
ARCHIVE_SHA256 = "9631b4f020199e580ba86178cb56c6e9b09f690c2369a80dc4334aa93f49c7fc"
ARCHIVE_SIZE = 239_275_554
REMARK_NAME = "remark.pdf"
REMARK_SHA256 = "3fc97784b71ddd44ff8aa0a177e99622a1c61b13cfa843a0989ee4a7a0cfeb8d"
PRIMARY_BASE = "https://alpo.ge/"
MIRROR_REPO = "https://github.com/leanprover-community/riemann-hypothesis"

# --------------------------------------------------------------------------- #
# PSE kernel constants (spec §0) — copied verbatim from pse-riemann
# --------------------------------------------------------------------------- #
SELF_WEIGHT = 0.70
OTHER_WEIGHT_MAX = 0.30
THETA_OPTIMAL = 30.00
THETA_HEALTHY = (25.00, 35.00)
THETA_TIMEAVG_HEALTHY = (27.50, 32.50)
SIGMA_HEALTHY = (0.015, 0.030)
SIGMA_SCHIZOID = 0.010
STABILITY_WINDOW = 10_000
ORGANELLE_MAX_SINGLE = 0.20
ORGANELLE_BUDGET_TOTAL = 0.30

# Guardian constants (spec §10)
BENIGN, ELEVATED, CRITICAL = 0, 1, 2
THREAT_TIER1 = "observe_report"
THREAT_TIER2 = "isolate_quarantine"
GUARDIAN_THETA_MIN, GUARDIAN_THETA_MAX = 25.00, 35.00
ANOMALY_AXES = ["connection_cadence", "endpoint_spread", "payload_entropy",
                "auth_failure_rate", "privesc_attempts", "egress_volume",
                "timing_regularity"]
AXIS_WEIGHTS = {
    "connection_cadence": 0.15, "endpoint_spread": 0.15, "payload_entropy": 0.10,
    "auth_failure_rate": 0.20, "privesc_attempts": 0.25, "egress_volume": 0.20,
    "timing_regularity": 0.10,
}
RISK_ELEVATED_T, RISK_CRITICAL_T = 0.35, 0.65
MUTUAL_SUM_T = 0.50
PRIVESC_CAP = 5.0

# --------------------------------------------------------------------------- #
# Profile — 16 GB desktop-class laptops (Acer i3-2330M, Dell i5-6600)
# --------------------------------------------------------------------------- #
LIM = dict(
    max_response_bytes=16 * 1024 * 1024,
    http_timeout=60.0,
    max_concurrent_fetch=2,
    max_graph_nodes=600,
)


def ensure_vault() -> None:
    for d in VAULT_DIRS:
        d.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(CONFIG_DIR, 0o700)
    except OSError:
        pass


def inside_vault(p: Path) -> bool:
    try:
        Path(p).resolve().relative_to(VAULT.resolve())
        return True
    except ValueError:
        return False


def inside_home(p: Path) -> bool:
    try:
        Path(p).resolve().relative_to(HOME.resolve())
        return True
    except ValueError:
        return False
