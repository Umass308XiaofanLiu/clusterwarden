"""Board tools for agents (MCP server)."""
import asyncio

import pytest

pytest.importorskip("mcp")
TOOLS = ["list_missing_descriptions", "job_sources", "write_description", "list_untranslated_descriptions", "write_translation", "jobdesc_status", "eta",
         "limit_risk", "limit_risk_overview", "usage_forecast", "list_incomplete_rows", "request_info", "close_ended_requests", "check_final_page", "apply_info"]


@pytest.fixture
def server(minute):
    import server
    return server


def test_every_tool_is_published_with_its_help(server):
    published = asyncio.run(server.mcp.list_tools())
    assert sorted(t.name for t in published) == sorted(TOOLS)
    assert all(t.description and "@" not in t.description.replace("@200", "") for t in published)


def test_job_sources_and_status(server):
    found = server.job_sources("bench", "77")
    assert "ablation_no_memory" in str(found)
    assert "error" not in server.jobdesc_status()


def test_remaining_time_and_limit(server):
    left = server.eta("hpc", "5010")
    assert left["progress"]["done"] == 88 and left["remaining_low_s"] < left["remaining_s"] < left["remaining_high_s"]
    seen = server.limit_risk_overview()
    assert seen["checked"] == 4 and seen["unchecked"]["no_time_limit"] == 4


def test_write_a_missing_description(server, minute):
    table = minute.board / "JOB_DESC_zh.tsv"
    before = table.read_text(encoding="utf-8")
    missing = server.list_missing_descriptions()["missing"]
    assert [(m["platform"], m["job_id"]) for m in missing] == [("hpc", "4991")]
    later = server.job_sources("hpc", "4991")["placeholder"]
    assert server.write_description("hpc", "4991", later, "train_small", later, later, dry_run=True)["ok"]
    assert table.read_text(encoding="utf-8") == before
    assert server.write_description("hpc", "4991", later, "train_small", later, later, dry_run=False)["ok"]
    assert table.read_text(encoding="utf-8").startswith(before) and "train_small" in table.read_text(encoding="utf-8")[len(before):]
    assert server.list_missing_descriptions()["count"] == 0


def test_ask_for_missing_facts_and_apply_the_answer(server, minute, tmp_path, monkeypatch):
    import json
    sent, ask = [], tmp_path / "ask"
    monkeypatch.setenv("CLUSTERWARDEN_INFO_REQ_DIR", str(ask))
    monkeypatch.setenv("CLUSTERWARDEN_OVERRIDES_PATH", str(tmp_path / "JOB_OVERRIDES.tsv"))
    monkeypatch.setattr(server, "_send_line", lambda *line: sent.append(line) or {"returncode": 0})
    table = minute.board / "JOB_DESC_zh.tsv"
    before = table.read_bytes()
    try:
        table.write_bytes(b"".join(x for x in before.splitlines(True) if not x.startswith(b"train_large_gpu\t")))
        assert ("hpc", "5010") in [(r["platform"], r["job_id"]) for r in server.list_incomplete_rows()["incomplete"]]
        asked = server.request_info("hpc", "5010")
        assert asked["ok"] and [x[:2] for x in sent] == [("agents:opencode_01", "agents:claude_01")]
        assert server.request_info("hpc", "5010")["status"] == "ALREADY_OPEN" and len(sent) == 1      # one open request per row
        answer = dict(asked["answer_template"], what="", description_zh="大模型训练，检查完整数据集", expected_cores=8)
        path = ask / "hpc_5010.json"
        path.write_text(json.dumps(dict(answer, rss_gb=3)), encoding="utf-8")
        assert not server.apply_info("hpc", "5010")["ok"]          # a measured or unknown field is refused
        path.write_text(json.dumps(answer), encoding="utf-8")
        done = server.apply_info("hpc", "5010")
        assert done["ok"], done
        assert "大模型训练" in table.read_text(encoding="utf-8") and "5010" in (tmp_path / "JOB_OVERRIDES.tsv").read_text(encoding="utf-8")
    finally:
        table.write_bytes(before)


def test_final_page_is_checked_without_sending(server, minute, monkeypatch):
    import json
    deploy = minute.out / "deploy"
    (deploy / "live.toml").write_text(f'board_path = "{minute.board / "BOARD.web.md"}"\nssh_hosts_file = "{deploy / "ssh_hosts.txt"}"\n')
    (deploy / "state.json").write_text(json.dumps({"source_utc": minute.payload["observed_at"]}))
    monkeypatch.setattr(server, "_send_line", lambda *line: pytest.fail("sent a message"))
    seen = server.check_final_page(send=False)
    assert seen["job_rows"] == 13 and seen["problem_count"] == 0, seen
