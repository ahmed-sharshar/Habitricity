"""Folders of the project. Both can be moved with an environment variable or a line in .env:

PVS_DATA_DIR    raw and processed datasets (default: data/ in the repository)
PVS_OUTPUT_DIR  plans, scores, tables and the cache of LLM replies (default: outputs/ in the repository)
"""
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"


def setting(name, default=None):
    """A setting from the environment, else from the .env file, else the default. Never printed or logged."""
    if os.environ.get(name):
        return os.environ[name]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name and value.strip():
                return value.strip().strip("'\"")
    return default


DATA = Path(setting("PVS_DATA_DIR", ROOT / "data"))
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
OUTPUTS = Path(setting("PVS_OUTPUT_DIR", ROOT / "outputs"))


def save(path, text):
    """Write a file in one step, with its folder: a stopped run or a parallel worker never leaves or reads half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.part")
    partial.write_text(text)
    partial.replace(path)
