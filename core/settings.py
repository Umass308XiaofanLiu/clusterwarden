"""Project settings of ClusterWarden: every name, path, host and user comes from one TOML file outside the code.

    export CLUSTERWARDEN_CONFIG=/path/to/project.toml

`projects/example/project.toml` documents every key. The keys become the constants below. Texts that contain a project
name are written with placeholders, for example "@CLUSTER_TITLE@ GPU"; T() fills them in. A placeholder is a constant
name of this module between two @ signs; any other text between @ signs is left alone.

Names (cluster, server, wslhost, control) are used in regular expressions and as keys of the board data, so they are
plain words: a letter followed by letters, digits or underscores.
"""
import os
import re
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent


class SettingsError(Exception):
    pass


def _load():
    path = os.environ.get("CLUSTERWARDEN_CONFIG")
    if not path:
        raise SettingsError("set CLUSTERWARDEN_CONFIG to your project.toml (see projects/example/project.toml)")
    with open(path, "rb") as stream:
        return tomllib.load(stream)


def _word(value, key):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", value):
        raise SettingsError("%s must be a plain word: a letter, then letters, digits or underscores" % key)
    return value


_c = _load()
_cluster, _server, _wsl, _control = (_c[k] for k in ("cluster", "server", "wslhost", "control"))
_paths, _win, _herdr, _names = _c["paths"], _c["windows"], _c["herdr"], _c["names"]

# ---------------------------------------------------------------- machines
# CLUSTER   the shared Slurm cluster, reached with `ssh <name>`
# SERVER    a Linux GPU server with its own Slurm, reached with `ssh <server.ssh>`
# WSLHOST   a Windows workstation whose Linux side runs in WSL, reached with `ssh <name> wsl ...`
# CONTROL   the machine this program runs on
CLUSTER, CLUSTER_TITLE = _word(_cluster["name"], "cluster.name"), _word(_cluster["title"], "cluster.title")
CLUSTER_UPPER = CLUSTER.upper()
SERVER, SERVER_TITLE = _word(_server["name"], "server.name"), _word(_server["title"], "server.title")
WSLHOST = _word(_wsl["name"], "wslhost.name")
CONTROL = _word(_control["name"], "control.name")
LOCAL_HOSTS = (SERVER, WSLHOST, CONTROL)

CLUSTER_USER = _cluster["user"]
CLUSTER_ACCOUNT = _cluster["account"]
CLUSTER_WORK = _cluster["work"]                  # the project's shared storage; its fill level is shown
CLUSTER_WORK_ALIAS = _cluster["work_alias"]      # a second path of the same storage (a link in the home folder)
CPU_PARTITIONS = tuple(_cluster["cpu_partitions"])       # exactly four are shown in the terminal board
X86_GPU_PARTITIONS = tuple(_cluster["x86_gpu_partitions"])
ARM_GPU_PARTITION = _cluster["arm_gpu_partition"]
ARM_GPU_TITLE = _cluster["arm_gpu_title"]
CLUSTER_PARTITIONS = " ".join((*CPU_PARTITIONS, *X86_GPU_PARTITIONS, ARM_GPU_PARTITION))
CLUSTER_GPU_PARTITIONS = ",".join((*X86_GPU_PARTITIONS, ARM_GPU_PARTITION))
CLUSTER_WORDS = _cluster["words"]                # regular expression: words that tell a text is about the cluster

SERVER_SSH = _server["ssh"]
SERVER_DATA = _server["data"]
SERVER_SLURM = _server["slurm_root"]             # folder with etc/slurm.conf and state/jobcomp.log of its Slurm
SERVER_GPU = _word(_server["gpu"], "server.gpu")         # the GPU model name as it stands in window titles
SERVER_GPU_TITLE = _server["gpu_title"]
WSLHOST_GPU_TITLE = _wsl["gpu_title"]
CONTROL_GPU_TITLE = _control["gpu_title"]
DISKS = {SERVER: tuple(_server["disks"]), WSLHOST: tuple(_wsl["disks"]), CONTROL: tuple(_control["disks"])}
LANE_PORTS = tuple(_control["model_ports"])      # local ports of the model servers

# ---------------------------------------------------------------- paths on the control machine
PROJECT_ROOT = _paths["project_root"]
BOARD_DIR = _paths["board_dir"]
DEPLOY_DIR = _paths["deploy_dir"]                # gate.json, live.toml, hosts.json and the built worker/ folder
SSH_HOSTS_FILE = _paths["ssh_hosts_file"]
INDEX_DIR = _paths["index_dir"]                  # compact index of the board history (eta.py)
TRACK_ROOT = _paths["track_root"]                # runtime files: tracking lists and logs
TRACK_LOG = _paths["track_log"]                  # <folder>/<file> below <track_root>/<agent>: one agent's checks of its jobs
TRACK_LIST = _paths["track_list"]                # list of the tracked jobs, as the page names it
LOCK_DIR = _paths["lock_dir"]                    # owner-only folder of the upload lock
BOARD_DIR_SHOWN = _paths["board_dir_shown"]      # the board folder as the page names it to its readers
TRIAGE_DIR = _paths["triage_dir"]                # relative to PROJECT_ROOT, like the next two
INFO_REQ_DIR = _paths["info_request_dir"]
PAGECHECK_DIR = _paths["page_check_dir"]

# ---------------------------------------------------------------- agent windows
TMUX_SESSION = _word(_win["tmux_session"], "windows.tmux_session")
COORDINATOR = _win["coordinator"]                # the agent that answers questions and submits jobs
TRACKER = _win["tracker"]                        # the agent that runs the board tools
MEMBERS = tuple(_win["members"])                 # agents whose runs may be described
CLAUDE_LANES = set(_win["claude_lanes"])         # windows whose Claude usage reading counts for the account
IDLE_SOURCE = _win["idle_source"]                # name of the program that writes why a window is idle, shown on the page
DISPLAY_WINDOW = _word(_win["display_window"], "windows.display_window")  # window that only shows the board; coloured with the Claude windows
TRACK_FEED = _win["track_feed"]                  # name of the program that feeds the tracking, shown when its data is old
GEMINI_POOL_NOTE = _win["gemini_pool_note"]
DELIVER_COMMAND = _win["deliver_command"]        # called with --from A --to B --text T
HERDR_SESSION = _herdr["session"]
HERDR_GROUPS = tuple((g["workspace"], g["title"]) for g in _herdr["groups"])

# ---------------------------------------------------------------- names inside the user's programs
SIM_PACKAGE = _word(_names["sim_package"], "names.sim_package")  # Python package whose use makes a job a simulation
SIM_WORDS = _names["sim_words"]                  # regular expression: command words of a simulation
PROGRESS_DIR = _names["progress_dir"]            # folder name of the shared progress files
SCHEMA_PREFIX = _names["schema_prefix"]

# ---------------------------------------------------------------- release tool (release_board.py)
CODE_DIR = _c["release"]["code_dir"]             # the installed copy of core/ that the two services run
RELEASE_ARCHIVE = _c["release"]["archive_dir"]   # backups and logs of the releases
UPLOAD_UNIT = _c["release"]["upload_unit"]       # systemd user service of the uploader

# ---------------------------------------------------------------- submission records (job_type.py)
SUBMIT_RECORDS = _c["submit"]["records_dir"]     # one JSON file per submission; an absent folder is fine
SUBMIT_PREFIX = _word(_c["submit"]["job_prefix"], "submit.job_prefix")
TEST_STAGES = _c["submit"]["test_stages"]        # regular expression: stages that are tests
FORMAL_STAGES = _c["submit"]["formal_stages"]    # regular expression: stages that build a part of a formal run

# ---------------------------------------------------------------- issue register (optional; board_detail.py issue_rows)
ISSUES_DB = _c.get("issues", {}).get("database", "")     # SQLite file; empty: the page has no such section
ISSUES_TABLE = _word(_c.get("issues", {}).get("table", "issues"), "issues.table")

_VALUES = {k: str(v) for k, v in list(globals().items()) if k.isupper() and not k.startswith("_") and isinstance(v, (str, int))}
_PLACEHOLDER = re.compile(r"@([A-Z][A-Z0-9_]*)@")


def T(text):
    """The text with every @NAME@ of this module replaced by its value."""
    return _PLACEHOLDER.sub(lambda m: _VALUES.get(m[1], m[0]), text)
