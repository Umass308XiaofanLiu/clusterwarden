"""Uploader: first upload, then one tick with an unchanged and one with a newer board. Network and curl are replaced."""
import hashlib
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def deployed(minute, tmp_path, monkeypatch):
    import upload
    import verify_access
    monkeypatch.setattr(upload, "DEPLOY_DIR", str(tmp_path))
    (tmp_path / "worker").mkdir()
    host, login = "board.example.workers.dev", "team.example.com"
    for name in ("worker.mjs", "page.mjs"):
        (tmp_path / "worker" / name).write_bytes((minute.out / "deploy/worker" / name).read_bytes())
    (tmp_path / "worker/wrangler.toml").write_text(
        f'name = "board"\n[[kv_namespaces]]\nbinding = "BOARD_KV"\nid = "ns"\n[vars]\nBOARD_HOST = "{host}"\n')
    board = tmp_path / "BOARD.web.md"
    board.write_bytes((minute.board / "BOARD.web.md").read_bytes())
    (tmp_path / "ssh_hosts.txt").write_bytes((minute.out / "deploy/ssh_hosts.txt").read_bytes())
    (tmp_path / "kv.token").write_text("placeholder\n")
    (tmp_path / "kv.token").chmod(0o600)
    inventory = dict(schema=1, access_login_host=login, access_login_path="/login", worker_version="v1", active=[host], disabled=[])
    (tmp_path / "hosts.json").write_text(json.dumps(inventory))

    def curl(cmd, **_):
        return subprocess.CompletedProcess(cmd, 0, f"HTTP/2 302\r\nlocation: https://{login}/login/x\r\n", "")
    proof = verify_access.matrix_digest(verify_access.verify_inventory(inventory, str(tmp_path / "REDIRECTS.json"), runner=curl))
    gate = dict(schema=1, code_release_sha256=upload.release_digest(str(tmp_path)), account_id="acc", namespace_id="ns", worker_version="v1",
                redirect_proof_sha256=proof, board_path=str(board), ssh_hosts_sha256=hashlib.sha256((tmp_path / "ssh_hosts.txt").read_bytes()).hexdigest(),
                worker_host=host)
    (tmp_path / "gate.json").write_text(json.dumps(gate))
    lines = dict(account_id="acc", namespace_id="ns", kv_key="board-current", board_path=board, ssh_hosts_file=tmp_path / "ssh_hosts.txt",
                 api_token_file=tmp_path / "kv.token", hosts_inventory=tmp_path / "hosts.json", gate_file=tmp_path / "gate.json",
                 seed_receipt=tmp_path / "FIRST_UPLOAD.json", state_file=tmp_path / "state.json")
    (tmp_path / "live.toml").write_text("schema = 1\n" + "".join(f'{k} = "{v}"\n' for k, v in lines.items()))
    return upload, upload.load_config(str(tmp_path / "live.toml")), curl, board


def test_seed_then_ticks(deployed, minute):
    upload, config, curl, board = deployed
    puts = []

    def adapter(url, method, body, headers):
        puts.append((url, method, json.loads(body)))
        return 200, '{"success": true}'
    receipt = upload.seed(config, adapter, runner=curl)
    assert receipt["status"] == "success" and len(puts) == 1 and puts[0][1] == "PUT"
    assert puts[0][2]["sections"] == minute.payload["sections"]
    hosts = upload.filter_board.read_ssh_hosts(config["ssh_hosts_file"])[0]
    assert upload.tick(config, hosts, adapter, runner=curl) == "skip_unchanged" and len(puts) == 1
    # The same board observed one minute later.
    text = board.read_text(encoding="utf-8")
    stamp = minute.payload["observed_at"]
    later = (datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) + timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert stamp in text
    board.write_text(text.replace(stamp, later), encoding="utf-8")
    assert upload.tick(config, hosts, adapter, runner=curl) == "success" and len(puts) == 2
