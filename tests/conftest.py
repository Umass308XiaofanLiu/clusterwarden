"""The tests run on the output of the demo: one real minute of the collector on invented machines (demo/run.py)."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
for folder in ("demo", "core/tools", "core"):
    sys.path.insert(0, str(ROOT / folder))


class Minute:
    def __init__(self, out):
        import run
        self.out, self.board = out, out / "board"
        self.env = run.run(out)
        self.payload = json.loads((out / "payload.json").read_text(encoding="utf-8"))
        self.snapshot = json.loads(next((self.board / "history").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[-1])

    def section(self, title):
        return next(s for s in self.payload["sections"] if s["title"] == title)["rows"]


@pytest.fixture(scope="session")
def minute(tmp_path_factory):
    made = Minute(tmp_path_factory.mktemp("demo"))
    os.environ["CLUSTERWARDEN_CONFIG"] = made.env["CLUSTERWARDEN_CONFIG"]      # before any module of core/ is imported
    return made
