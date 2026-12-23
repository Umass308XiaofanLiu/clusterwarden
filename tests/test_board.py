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
    jobs = {r[0]: r for r in minute.section("作业清单") if r[12] != "其他用户"}
    assert {"sweep_lr_cpu", "train_large_gpu", "evaluate_large", "train_medium", "evaluate_medium", "sweep_seed", "ablation_no_memory",
            "sweep_batch_size"} == set(jobs)
    assert "学习率扫描" in str(jobs["sweep_lr_cpu"]) and "104/300 epoch" in str(jobs["sweep_lr_cpu"])
    assert "130/600" in str(jobs["ablation_no_memory"])


def test_held_job_is_not_counted_as_waiting(minute):
    state = {r[0]: r[11] for r in minute.section("作业清单")}
    assert state["sweep_batch_size"] == "暂停" and state["sweep_seed"] == "排队" and state["evaluate_large"] == "等待"


def test_held_job_says_what_it_waits_for(minute):
    held = next(r for r in minute.section("作业清单") if r[11] == "暂停")
    assert held[2] == "HPC" and held[15] == "5030" and held[19] == "在等：学习率扫描结束"


def test_other_users_get_one_row_each(minute):
    rows = {(r[0], r[2]): r for r in minute.section("作业清单") if r[12] == "其他用户"}
    assert rows["carol", "atlas"][3] == 12.5 and rows["carol", "atlas"][5] == 9.7 and ("无", "bench") in rows
    assert rows["我们课题组", "HPC"][3] == 96 and rows["我们课题组", "HPC"][5] == 412.3
    assert rows["整个集群", "HPC"][3] == 40 * 55 + 60 * 43 + 8 * 50 + 8 * 36


def test_many_held_packages_keep_the_other_users(minute):
    import board_detail
    like = next(r for r in minute.section("作业清单") if r[11] == "暂停")
    rows = [[f"pack_{i}", *like[1:]] for i in range(50)] + [r for r in minute.section("作业清单") if r[11] != "暂停"]
    capped = board_detail._cap_job_rows(rows, 30)
    assert [r for r in capped if r[12] == "其他用户"] == [r for r in rows if r[12] == "其他用户"]
    held = [r for r in capped if r[11] == "暂停"]
    assert len(held) == 15 and held[-1][0] == "其余 36 个包" and sum(r[17] for r in held) == 50


def test_issue_register_is_optional_and_read_only(minute, tmp_path):
    import board_detail
    db = minute.out / "issues.sqlite"
    assert minute.section("问题登记") == [["合计", None, None, None, "未解决 2，其中 1 个影响数字或会中断运行；已修待核实 0"],
                                         ["I-3", "期限 01-20 12:00", "影响报告数字", "2026-01-07", "Two seeds of the sweep used the same data order"]]
    assert board_detail.issue_rows(str(db), "issues") == minute.section("问题登记")
    assert board_detail.issue_rows("") == [] and board_detail.issue_rows(str(tmp_path / "none.sqlite")) == []
    assert not (tmp_path / "none.sqlite").exists()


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


def shown(page):
    """The sections of a Worker answer without the one the Worker itself makes from the window list."""
    return [s for s in page["sections"] if s["title"] != "窗口逐项明细"]


def worker_answer(minute, payload):
    """What the built Worker answers on /api/board for one payload: (HTTP status, answer)."""
    script = """
import {pathToFileURL} from 'node:url'; import fs from 'node:fs';
const w=(await import(pathToFileURL(process.argv[1]).href)).default, kv=fs.readFileSync(0,'utf8');
const r=await w.fetch(new Request('https://board.example/api/board'),{BOARD_HOST:'board.example',ACCESS_AUD:'a',BOARD_KV:{get:async()=>kv}},{access:{aud:'a'}});
console.log(JSON.stringify([r.status,await r.json()]));
"""
    run = subprocess.run(["node", "--input-type=module", "-e", script, str(minute.out / "deploy/worker/worker.mjs")], input=json.dumps(payload, ensure_ascii=False),
                         capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


def test_worker_accepts_what_collector_and_uploader_build(minute):
    status, page = worker_answer(minute, minute.payload)
    assert status == 200 and minute.payload["sections"], page
    assert shown(page) == minute.payload["sections"]         # nothing dropped, nothing emptied
    assert {"窗口逐项明细", "问题登记"} <= {s["title"] for s in page["sections"]}


def test_worker_knows_every_section_of_the_collector(minute):
    import board_detail
    source = (minute.out / "deploy/worker/worker.mjs").read_text(encoding="utf-8")
    known = source[source.index("const detailSections"):]
    for title, (group, columns, _) in board_detail.SECTION_SPECS.items():
        block = known[known.index(f'"{title}": ['):]
        assert re.findall(r'"([^"]*)"', block)[1:len(columns) + 2] == [group, *columns], title


def test_worker_drops_an_unknown_section_only(minute):
    extra = dict(minute.payload["sections"][0], title="a section of a newer collector")
    status, page = worker_answer(minute, dict(minute.payload, sections=[extra, *minute.payload["sections"]]))
    assert status == 200 and shown(page) == minute.payload["sections"]


def test_reworded_note_does_not_stop_the_page_and_is_cleaned(minute, tmp_path):
    import board_detail
    import filter_board
    text, marker, detail = (minute.board / "BOARD.web.md").read_text(encoding="utf-8").partition(board_detail.MARKER)
    detail = json.loads(detail)
    detail["sections"][0]["note"] = "an earlier wording, password=123456"
    other = tmp_path / "BOARD.web.md"
    other.write_text(text + marker + json.dumps(detail, ensure_ascii=False), encoding="utf-8")
    payload = json.loads(filter_board.build_payload(str(other), filter_board.read_ssh_hosts(str(minute.out / "deploy/ssh_hosts.txt"))[0])[0])
    assert payload["sections"][0]["note"].startswith("an earlier wording") and "123456" not in payload["sections"][0]["note"]
    assert worker_answer(minute, payload)[1]["sections"][0]["title"] == detail["sections"][0]["title"]


def test_worker_refuses_a_broken_known_section(minute):
    broken = [dict(minute.payload["sections"][0], columns=["x"]), *minute.payload["sections"][1:]]
    status, page = worker_answer(minute, dict(minute.payload, sections=broken))
    assert not page.get("sections")


def test_built_worker_has_no_open_placeholder(minute):
    for name in ("worker.mjs", "page.mjs"):
        built = minute.out / "deploy/worker" / name
        assert not re.search(r"@[A-Z][A-Z0-9_]*@", built.read_text(encoding="utf-8"))
        subprocess.run(["node", "--check", str(built)], check=True)
