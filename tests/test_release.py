"""Release tool against a local target folder (local_target.py): nothing is contacted and nothing is uploaded."""
import json
import shutil
import subprocess
import sys
import threading

import pytest

import local_target
from conftest import ROOT

# The tool waits several seconds between its looks at the board and the journal; the test shortens these waits.
RUN = "import sys, time; nap = time.sleep; time.sleep = lambda s: nap(min(s, .2)); sys.path.insert(0, sys.argv.pop(1)); import release_board; sys.exit(release_board.main())"


class Target:
    def __init__(self, path):
        import run
        self.path, self.board, self.deploy, self.code = path, path / "board", path / "deploy", path / "live/core"
        env = run.prepare(path)
        self.env = dict(env, LOCAL_TARGET=str(path), HOME=str(path / "home"), PATH=f"{ROOT}/tests/bin:{env['PATH']}")
        shutil.copytree(ROOT / "core", self.code, ignore=shutil.ignore_patterns("__pycache__"))
        self.collect()
        subprocess.run([sys.executable, "-B", ROOT / "web/build.py", path / "page"], env=self.env, check=True, stdout=subprocess.DEVNULL)
        local_target.prepare(path, self.board / "BOARD.web.md", path / "deploy/ssh_hosts.txt", path / "page", self.env)
        self.ctl("start")

    def collect(self):
        subprocess.run([sys.executable, "-B", self.code / "collect_board.py", "once", self.board], env=self.env, check=True, stdout=subprocess.DEVNULL)

    def ctl(self, action):
        return subprocess.run(["systemctl", "--user", action, "clusterwarden-upload.service"], env=self.env, capture_output=True, text=True).stdout.strip()

    def stage(self, name, files):
        for rel, text in files.items():
            (self.path / name / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.path / name / rel).write_text(text, encoding="utf-8")
        return self.path / name

    def release(self, staged, *more):
        """Run the tool while the installed collector writes a new board again and again, as its service does every minute."""
        done = threading.Event()

        def service():
            while not done.wait(0.5):
                self.collect()
        thread = threading.Thread(target=service)
        thread.start()
        try:
            return subprocess.run([sys.executable, "-B", "-c", RUN, str(ROOT / "core"), "--staged", str(staged), *more], env=self.env,
                                  capture_output=True, text=True, timeout=120)
        finally:
            done.set()
            thread.join()

    def gate(self):
        return json.loads((self.deploy / "gate.json").read_text())

    def version(self):
        return (self.path / "cloud/versions.txt").read_text().split()[-1]


@pytest.fixture(scope="module")
def target(minute, tmp_path_factory):
    made = Target(tmp_path_factory.mktemp("release"))
    yield made
    made.ctl("stop")


def test_dry_run_changes_nothing(target):
    page = (target.deploy / "worker/page.mjs").read_text(encoding="utf-8")
    staged = target.stage("stage_page", {"deploy/worker/page.mjs": page + "// next release\n"})
    before = target.gate(), target.version()
    run = target.release(staged, "--dry-run", "--scratch", str(target.path / "dry"))
    assert run.returncode == 0, run.stdout
    assert "DRY-RUN DONE" in run.stdout and (target.gate(), target.version()) == before and target.ctl("is-active") == "active"


def test_page_release_deploys_and_rebinds(target):
    old = target.version()
    run = target.release(target.path / "stage_page")
    assert run.returncode == 0, run.stdout
    gate = target.gate()
    assert target.version() != old and gate["worker_version"] == target.version()
    assert (target.path / "cloud" / target.version() / "page.mjs").read_text(encoding="utf-8").endswith("// next release\n")
    assert target.ctl("is-active") == "active" and json.loads((target.path / "cloud/kv.json").read_text())["sections"]


def test_core_release_leaves_the_worker_alone(target):
    version = target.version()
    files = {f"core/{n}": (ROOT / "core" / n).read_text(encoding="utf-8") for n in ("upload.py", "tools/eta.py")}
    files["core/collector.py"] = (ROOT / "core/collector.py").read_text(encoding="utf-8") + "# next release\n"
    run = target.release(target.stage("stage_core", files))
    assert run.returncode == 0, run.stdout
    assert "fresh board 2/2 accepted" in run.stdout and target.version() == version
    assert (target.code / "collector.py").read_text(encoding="utf-8").endswith("# next release\n")


def test_lost_protection_rolls_back(target):
    """The new page answers without a sign-in: the tool notices it, restores files, bindings and Worker, and uploads go on."""
    page, version, gate = (target.deploy / "worker/page.mjs").read_text(encoding="utf-8"), target.version(), target.gate()
    run = target.release(target.stage("stage_open", {"deploy/worker/page.mjs": page + local_target.OPEN + "\n"}))
    assert run.returncode == 1 and "verify_access --live failed" in run.stdout and "ROLLBACK COMPLETE" in run.stdout, run.stdout
    assert target.version() == version and target.gate() == gate and target.ctl("is-active") == "active"
    assert (target.deploy / "worker/page.mjs").read_text(encoding="utf-8") == page
