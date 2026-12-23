#!/usr/bin/env python3
"""jobdesc-add: the coordinator's way to add one JOB_DESC_zh.tsv row. Replaces printf appends.

Same lock, validator, append-only write and audit as the MCP tool write_description (module jobdesc.py).

  jobdesc-add <server>:1234 "说明文字"       row bound to exactly that run (all members of an array)

The run must be RUNNING or PENDING in the scheduler, or an ended job the board still lists (24 h), or a resident
process (target <server>:proc:observer.py, key = the anchored process name) according to a fresh, complete board
snapshot (all four platforms), shown on the board, and not already described by another window (rows of the tracker agent
may be superseded).
Name patterns (--regex) are gone: new rows are always exact platform + job id; old pattern rows keep resolving.
Options: --dry-run
         --at-submission  for a job just submitted: the scheduler must already confirm that exact job id as
                          PENDING/RUNNING and show it on the board; only incomplete views of OTHER platforms (and a
                          partial process scan of its own platform) are tolerated, and then only when the row that
                          leaves the board's row window is older than 72 h. The snapshot age and the job's own queue read
                          are never skipped. If the board has not shown the job yet, write the line later.
         --author the coordinator agent (default)
Exit: 0 written; 2 correct no-write (another author shown, ended, unchanged); 1 refused or error; 3 HOLD after a write.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))       # core/: settings and the board modules
from settings import COORDINATOR, T  # noqa: E402

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobdesc as J                                             # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jobdesc-add", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help=T("<platform>:<job id>, platform one of @SERVER@, @WSLHOST@, @CONTROL@, @CLUSTER@"))
    ap.add_argument("description")
    ap.add_argument("--author", default=COORDINATOR)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--at-submission", action="store_true")
    a = ap.parse_args(argv)
    m = re.fullmatch(T(r"(@SERVER@|@WSLHOST@|@CONTROL@|@CLUSTER@):(\d+(?:_\d+)?|proc:[A-Za-z0-9_.\-]{1,80})"), a.target or "")
    if not m:
        ap.error(T("target must look like @SERVER@:1234"))

    def run():
        return J.write_row(J.Paths(), m[1], m[2], a.description, a.author, policy="coordinator",
                           dry_run=a.dry_run, at_submission=a.at_submission)
    out = J._result(run)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
