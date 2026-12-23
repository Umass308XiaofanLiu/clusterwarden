"""A local target for the release tool: one folder that stands for the installed code, the deploy folder, systemd and Cloudflare.

    <target>/live/core/           the installed code
    <target>/deploy/              the private files of the uploader and worker/
    <target>/cloud/               deployed Worker versions, versions.txt, kv.json (the uploaded board), requests.log
    <target>/unit.pid, journal.log  the uploader service

tests/bin/{systemctl,journalctl,npx,curl} call this file. The uploader that `systemctl start` runs is the real loop of the installed
code; only its PUT writes to cloud/kv.json. A deployed page that contains OPEN answers
without a sign-in: the protection failure that the tool must notice.
"""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

HOST, LOGIN = "board.example.workers.dev", "team.example.com"
OPEN = "// this page lost its sign-in"
WORKER = ("page.mjs", "worker.mjs", "wrangler.toml")
LOOP = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import upload
def put(url, method, body, headers, timeout=15):
    assert method == "PUT"
    (Path(sys.argv[2]) / "kv.json").write_bytes(body)
    return 200, '{"success": true}'
upload.real_adapter = put
sys.exit(upload.main(sys.argv[3:]))
"""


def code_dir(target):
    return os.environ.get("LOCAL_CODE", str(target / "live/core"))


def deploy_dir(target):
    return Path(os.environ.get("LOCAL_DEPLOY", target / "deploy"))


def uploader(target, command, *more):
    d = deploy_dir(target)
    return [sys.executable, "-B", "-u", "-c", LOOP, code_dir(target), str(target / "cloud"), command, "--config", str(d / "live.toml"),
            "--gate", str(d / "gate.json"), "--receipt", str(d / "FIRST_UPLOAD.json"), "--pid", str(d / "uploader.pid"), *more]


def new_version(target):
    version = str(uuid.uuid4())
    folder = target / "cloud" / version
    folder.mkdir(parents=True)
    for name in WORKER:
        shutil.copyfile(deploy_dir(target) / "worker" / name, folder / name)
    with (target / "cloud/versions.txt").open("a") as f:
        f.write(version + "\n")
    return version


def pid_of(target):
    try:
        pid = int((target / "unit.pid").read_text())
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return pid if state != "Z" else None
    except (OSError, ValueError, IndexError):
        return None


def systemctl(target, args):
    action = args[1]
    pid = pid_of(target)
    if action == "is-active":
        print("active" if pid else "inactive")
        return 0 if pid else 3
    if action == "stop" and pid:
        os.kill(pid, signal.SIGTERM)
        while pid_of(target):
            time.sleep(0.05)
    if action == "start" and not pid:
        with (target / "journal.log").open("a") as log:
            p = subprocess.Popen(uploader(target, "loop", "--interval", "1"), stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        (target / "unit.pid").write_text(str(p.pid))
    return 0


def npx(target, args):
    if args[:2] == ["wrangler", "deploy"] and "--dry-run" in args:
        return 0
    versions = (target / "cloud/versions.txt").read_text().split()
    if args[:3] == ["wrangler", "deployments", "list"]:
        for v in versions:
            print(f"Created:     2026-01-01\nVersion(s):  (100%) {v}\n")
    elif args[:2] == ["wrangler", "deploy"]:
        print("Current Version ID:", new_version(target))
    elif args[:2] == ["wrangler", "rollback"] and args[2] in versions:
        with (target / "cloud/versions.txt").open("a") as f:
            f.write(args[2] + "\n")
    else:
        return 1
    return 0


def curl(target, args):
    url = args[-1]
    with (target / "cloud/requests.log").open("a") as f:
        f.write(url + "\n")
    version = (target / "cloud/versions.txt").read_text().split()[-1]
    if OPEN in (target / "cloud" / version / "page.mjs").read_text(encoding="utf-8"):
        print("HTTP/2 200\r\n\r")
    else:
        print(f"HTTP/2 302\r\nlocation: https://{LOGIN}/login/x\r\n\r")
    return 0


def prepare(target, board, ssh_hosts, worker, env):
    """Deploy folder with consistent bindings, version 1 in the cloud, and the first upload. The installed code must be in place."""
    d = deploy_dir(target)
    for folder in (d / "worker", target / "cloud"):
        folder.mkdir(parents=True, exist_ok=True)
    for name in ("page.mjs", "worker.mjs"):
        shutil.copyfile(Path(worker) / name, d / "worker" / name)
    (d / "worker/wrangler.toml").write_text(f'name = "board"\n[[kv_namespaces]]\nbinding = "BOARD_KV"\nid = "ns"\n[vars]\nBOARD_HOST = "{HOST}"\n')
    (d / "ssh_hosts.txt").write_bytes(Path(ssh_hosts).read_bytes())
    (d / "kv.token").write_text("placeholder\n")
    (d / "kv.token").chmod(0o600)
    version = new_version(target)
    (d / "hosts.json").write_text(json.dumps(dict(schema=1, access_login_host=LOGIN, access_login_path="/login", worker_version=version, active=[HOST], disabled=[])))
    lines = dict(account_id="acc", namespace_id="ns", kv_key="board-current", board_path=board, ssh_hosts_file=d / "ssh_hosts.txt", api_token_file=d / "kv.token",
                 hosts_inventory=d / "hosts.json", gate_file=d / "gate.json", seed_receipt=d / "FIRST_UPLOAD.json", state_file=d / "state.json")
    (d / "live.toml").write_text("schema = 1\n" + "".join(f'{k} = "{v}"\n' for k, v in lines.items()))
    code = "import sys; sys.path.insert(0, sys.argv[1]); import json, upload, verify_access as v; print(upload.release_digest(sys.argv[2])); " \
           "print(v.matrix_digest(v.verify_inventory(json.load(open(sys.argv[2] + '/hosts.json')), sys.argv[2] + '/REDIRECTS.json')))"
    digest, proof = subprocess.run([sys.executable, "-B", "-c", code, code_dir(target), str(d)], env=env, check=True, capture_output=True, text=True).stdout.split()
    (d / "gate.json").write_text(json.dumps(dict(schema=1, code_release_sha256=digest, account_id="acc", namespace_id="ns", worker_version=version,
                                                 redirect_proof_sha256=proof, board_path=str(board), worker_host=HOST,
                                                 ssh_hosts_sha256=hashlib.sha256(Path(ssh_hosts).read_bytes()).hexdigest())))
    subprocess.run(uploader(target, "seed"), env=env, check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit({"systemctl": systemctl, "npx": npx, "curl": curl,
              "journalctl": lambda t, a: print((t / "journal.log").read_text(), end="") if (t / "journal.log").exists() else 0}
             [sys.argv[1]](Path(os.environ["LOCAL_TARGET"]), sys.argv[2:]))
