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
