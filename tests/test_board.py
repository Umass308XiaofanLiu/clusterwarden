"""Collector, page projection and Worker."""
import json
import re
import subprocess

from conftest import ROOT


def test_collector_reads_every_machine(minute):
    snap = minute.snapshot
    assert not snap["hpc"].get("error") and [j["id"] for j in snap["hpc"]["jobs"]] == ["5001_0", "5001_1", "5001_2", "5010", "5001_3", "5020", "5030"]
    running = {h: sorted(k for k, j in snap["local"][h]["slurm"].items() if j["state"] == "RUNNING") for h in ("atlas", "bench", "desk")}
    assert running == {"atlas": ["310_0", "310_1", "322"], "bench": ["77"], "desk": []}
    assert [w["name"] for w in snap["windows"]] == ["claude_01", "claude_02", "codex_01", "gemini_01", "opencode_01"]


def test_free_cores_and_cards(minute):
    capacity = {r[0]: r[1:3] for r in minute.section("平台容量")}
    assert capacity["HPC cpu"] == [180, 2560]
    assert capacity["atlas"] == [256 - 64, 256] and capacity["bench"] == [104 - 32, 104] and capacity["desk"] == [52, 52]
    assert [r[:3] for r in minute.section("HPC GPU 分区")][0] == ["gpu", 1, 24]
    assert {(r[0], r[1]): r[2] for r in minute.section("本地 GPU")}[("bench", "1 · NVIDIA RTX 6000")] == 25.8


def test_descriptions_and_progress_reach_the_page(minute):
    jobs = {r[0]: r for r in minute.section("作业清单")}
    assert {"sweep_lr_cpu", "train_large_gpu", "evaluate_large", "train_medium", "evaluate_medium", "sweep_seed", "ablation_no_memory",
            "sweep_batch_size"} == set(jobs)
    assert "学习率扫描" in str(jobs["sweep_lr_cpu"]) and "104/300 epoch" in str(jobs["sweep_lr_cpu"])
    assert "130/600" in str(jobs["ablation_no_memory"])


def test_held_job_is_not_counted_as_waiting(minute):
    state = {r[0]: r[11] for r in minute.section("作业清单")}
    assert state["sweep_batch_size"] == "暂停" and state["sweep_seed"] == "排队" and state["evaluate_large"] == "等待"


def test_job_type_comes_from_the_submission_record(minute, tmp_path):
    import job_type
    (tmp_path / "sub-0123abcd.json").write_text(json.dumps({"mode": "formal", "expected_stages": ["preflight", "train"]}))
    kind = lambda name: job_type.job_type(name, "脚本", job_type.record_of(name, tmp_path))
    assert kind("cwsub_0123abcd_train_large") == "仿真" and kind("cwsub_0123abcd_preflight_large") == "测试"
    assert kind("smoke_large") == "测试" and kind("collect_logs") == "脚本"


def test_failure_within_a_day_is_listed(minute):
    assert ["4991", "train_small", "TIMEOUT"] in [r[:3] for r in minute.section("HPC 近期失败")]


def test_terminal_board(minute):
    text = (minute.board / "BOARD_zh.txt").read_text(encoding="utf-8")
    assert "sweep_lr_cpu [5001]" in text and "claude_01" in text


def test_worker_serves_the_page_only_behind_sign_in(minute):
    script = """
import {pathToFileURL} from 'node:url'; import fs from 'node:fs';
const w=(await import(pathToFileURL(process.argv[1]).href)).default, kv=fs.readFileSync(process.argv[2],'utf8');
const env={BOARD_HOST:'board.example',ACCESS_AUD:'a',BOARD_KV:{get:async()=>kv}}, get=(p,ctx)=>w.fetch(new Request('https://board.example'+p),env,ctx);
for(const p of ['/','/app.js','/style.css','/api/board','/robots.txt','/other']) console.log(p,(await get(p,{access:{aud:'a'}})).status,(await get(p,{})).status);
const page=await (await get('/api/board',{access:{aud:'a'}})).json(); console.log(JSON.stringify(page.sections.map(s=>s.title)));
"""
    run = subprocess.run(["node", "--input-type=module", "-e", script, str(minute.out / "deploy/worker/worker.mjs"), str(minute.out / "payload.json")],
                         capture_output=True, text=True, check=True)
    lines = run.stdout.split("\n")
    assert lines[:4] == ["/ 200 403", "/app.js 200 403", "/style.css 200 403", "/api/board 200 403"]
    assert lines[5] == "/other 404 403"
    assert set(json.loads(lines[6])) >= {s["title"] for s in minute.payload["sections"]}


def test_built_worker_has_no_open_placeholder(minute):
    for name in ("worker.mjs", "page.mjs"):
        built = minute.out / "deploy/worker" / name
        assert not re.search(r"@[A-Z][A-Z0-9_]*@", built.read_text(encoding="utf-8"))
        subprocess.run(["node", "--check", str(built)], check=True)
