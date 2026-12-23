"""Progress files: the example of the README is read as the README says."""
import datetime as dt
import json
import re

from conftest import ROOT


def collector_functions():
    text = (ROOT / "core/collect_board.py").read_text(encoding="utf-8")
    space = {"__name__": "collector", "__file__": str(ROOT / "core/collect_board.py")}
    exec(compile(text[:text.index("\nscript, args = ")], "collect_board.py", "exec"), space)
    return space


def test_readme_example(minute):
    readme = (ROOT / "README.md").read_text(encoding="utf-8").split("## Progress files")[1]
    body = re.search(r"```json\n(\{\n.*?\"slurm_job\".*?\})\n```", readme, re.S)[1]
    record = json.loads(body)
    now = dt.datetime.fromtimestamp(record["updated_at"] + 60, dt.timezone.utc)
    found = collector_functions()["progress_file"](body, {record["slurm_job"]}, now)
    assert (found["done"], found["total"], found["unit"], found["age"], found["phase"]) == (record["done"], record["total"], record["unit"], 60, (2, 3))


def test_files_of_one_job_are_added_up(minute):
    space, now = collector_functions(), dt.datetime.now(dt.timezone.utc)
    files = [json.dumps(dict(slurm_job="7", unit="row", done=d, total=10, updated_at=now.timestamp() - 5)) for d in (4, 6)]
    merged = space["progress_files"](files, "7", None, now)
    assert merged["done"] == 10 and merged["total"] == 20
