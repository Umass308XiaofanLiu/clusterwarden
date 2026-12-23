#!/usr/bin/env python3
"""The demo: one minute of the real collector on invented machines, then the page of that minute.

    python3 demo/run.py [OUTPUT_FOLDER]        (default: demo/out)

Nothing is contacted: demo/bin stands first on PATH and answers for ssh, tmux and the other programs (demo/synthetic.py).
HOME is a folder inside the output, so no file of your own account is read. At the end the program prints the command that
shows the page on 127.0.0.1.
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DESCRIPTIONS = [("sweep_lr_cpu", "学习率扫描：比较四个学习率的训练曲线"), ("train_large_gpu", "大模型训练：完整数据集，单张显卡"),
                ("evaluate_large", "大模型评估：训练结束后在测试集上打分"), ("train_medium", "中等模型训练：两个随机种子"),
                ("evaluate_medium", "中等模型评估：四百个回合"), ("sweep_seed", "随机种子扫描：四个种子，排队中"),
                ("ablation_no_memory", "消融实验：去掉记忆模块"),
                ("sweep_batch_size", "批大小扫描：先按住，学习率扫描结束后放行")]

ISSUES = [("I-1", "open", "speed", "2026-01-05 10:00", "", "Loading the data takes longer than the training step"),
          ("I-2", "fixed_verified", "crash", "2026-01-06 09:00", "", "The evaluation stopped when the disk was full"),
          ("I-3", "open", "numbers", "2026-01-07 09:00", "2026-01-20 12:00", "Two seeds of the sweep used the same data order")]


def prepare(out):
    """Write the demo's configuration and tables; return the environment for the programs."""
    out = Path(out).resolve()
    home, board = out / "home", out / "board"
    for folder in (home / ".cache/resboard_claude", board, out / "deploy", out / "track", out / "project"):
        folder.mkdir(parents=True, exist_ok=True)
    text = (ROOT / "projects/example/project.toml").read_text(encoding="utf-8")
    for old, new in (("/home/alice/.config/clusterwarden", out / "deploy"), ("/home/alice/board", board),
                     ("/home/alice/.local/state/clusterwarden", out / "track"), ("/home/alice/.local/lib/clusterwarden", out), ("/home/alice/project", out / "project")):
        text = text.replace(f'"{old}', f'"{new}')
    text += f'\n[issues]\ndatabase = "{out / "issues.sqlite"}"\ntable = "issues"\n'
    (out / "project.toml").write_text(text, encoding="utf-8")
    con = sqlite3.connect(out / "issues.sqlite")
    with con:
        con.execute("CREATE TABLE IF NOT EXISTS issues (id TEXT PRIMARY KEY, state TEXT, affects TEXT, found_et TEXT, next_check TEXT, title_zh TEXT)")
        con.executemany("INSERT OR REPLACE INTO issues VALUES (?,?,?,?,?,?)", ISSUES)
    con.close()
    (board / "HOLDS_zh.tsv").write_text("hpc:5030\t学习率扫描结束\tclaude_01\t-\n", encoding="utf-8")
    (out / "deploy/ssh_hosts.txt").write_text((ROOT / "deploy/ssh_hosts.example.txt").read_text(encoding="utf-8"), encoding="utf-8")
    for name in ("JOB_DESC_zh.tsv.lock", ".JOB_OVERRIDES.tsv.lock"):
        (board / name).touch()
    now = int(time.time())
    reset = now + 3 * 86400
    (board / "JOB_DESC_zh.tsv").write_text("pattern\tdescription\tauthor\ttime_ET\n" + "".join(f"{n}\t{d}\topencode_01\t-\n" for n, d in DESCRIPTIONS), encoding="utf-8")
    (board / "USAGE_HISTORY.tsv").write_text("time\tsubscription\tused_pct\treset_time\n" + "".join(
        f"{now - 1800 * i}\tClaude\t{42 - i // 5}\t{reset}\n" for i in range(150, 0, -1)), encoding="ascii")
    (home / ".cache/resboard_claude/usage.json").write_text(json.dumps(dict(percent=42, reset_at=reset, probed_at=now)))
    return dict(os.environ, HOME=str(home), CLUSTERWARDEN_CONFIG=str(out / "project.toml"), PYTHONDONTWRITEBYTECODE="1",
                PATH=f"{HERE / 'bin'}:{os.environ['PATH']}", TZ="America/New_York")


def run(out):
    out = Path(out).resolve()
    env = prepare(out)
    py = [sys.executable, "-B"]
    subprocess.run([*py, ROOT / "core/collect_board.py", "once", out / "board"], env=env, check=True)
    payload = subprocess.run([*py, "-c", "import sys, filter_board as f; h = f.read_ssh_hosts(sys.argv[2])[0]; "
                              "sys.stdout.buffer.write(f.build_payload(sys.argv[1], h)[0])", out / "board/BOARD.web.md",
                              out / "deploy/ssh_hosts.txt"], env=dict(env, PYTHONPATH=str(ROOT / "core")), check=True, stdout=subprocess.PIPE).stdout
    (out / "payload.json").write_bytes(payload)
    subprocess.run([*py, ROOT / "web/build.py", out / "deploy/worker"], env=env, check=True, stdout=subprocess.DEVNULL)
    return env


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "out").resolve()
    run(target)
    print(f"board text : {target}/board/BOARD_zh.txt")
    print(f"show page  : node {ROOT}/web/serve.mjs {target}/deploy/worker {target}/payload.json")
