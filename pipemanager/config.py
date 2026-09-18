"""
Environment-driven configuration for pipemanager.

Required env vars:
    EMOTILITY_ROOT_DATA      — root data directory
    EMOTILITY_CFG            — path to config.ini; scripts.toml must live alongside it
    EMOTILITY_PROJECT_DATASETS — path to the project_datasets.csv dataset log
"""

import os
from pathlib import Path

EMOTILITY_CFG = os.getenv("EMOTILITY_CFG", "")
ROOT_DATA_DIR = os.getenv("EMOTILITY_DATA", "")
PROJECT_DATASETS = os.getenv("EMOTILITY_PROJECT_DATASETS", "")

if EMOTILITY_CFG:
    _cfg_path = Path(EMOTILITY_CFG)
    SCRIPTS_TOML = str(_cfg_path.parent / "scripts.toml")
    PROJECT_ROOT = str(_cfg_path.parent.parent)
else:
    SCRIPTS_TOML = ""
    PROJECT_ROOT = ""
