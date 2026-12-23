# ClusterWarden: an MCP server and live board for shared Slurm machines

**ClusterWarden is an MCP (Model Context Protocol) server plus a live board that lets several AI agents share Slurm machines under common rules.**

[中文简介](README_zh.md)

## What it is

Several AI agents (Claude Code, Codex, OpenCode or any other MCP client) and the people who run them use the same Slurm cluster and the same few GPU
machines. ClusterWarden gives all of them one current picture and one set of tested tools:

- **The MCP server** has 15 tools. An agent asks how long a job still needs, which jobs will hit their time limit, or which jobs nobody has described,
  and writes the missing facts through tools that check every entry.
- **The live board** shows every minute what runs where: free cores, memory, GPUs and disks, every job with progress and remaining time, every
  agent window with its state, and the weekly usage of the AI accounts. It is a text file for the terminal and a private web page for people.

![The board with invented demo data](docs/board-demo.png)

*The page of the demo, switched to English. All machines, jobs and agents in it are invented.*

## Why MCP

An agent with only a shell reads the queue in its own way, does the arithmetic in its head and edits shared files directly.
With several agents that gives several different answers. ClusterWarden divides the work differently:

- **Scripts decide pass or refuse.** The tools compute every number and check every entry. A tool that cannot give an honest answer, for example because the
  last reading is older than ten minutes, refuses and says why.
- **Agents repair.** The agent reads the reason, corrects the entry or asks for the missing fact, and calls the tool again.
- **Humans grant.** What a check cannot decide is left to a person. Today this is the sign-in check of the web page: if it fails, uploads stop until a person has
  looked. Grants for submitting jobs are planned together with the submit tool.

MCP makes this the same for every client: one server, the same tool names, the same rules, whatever model is behind the agent.

## Status

| Part | State |
|---|---|
| MCP server with 15 tools | works |
| Board in the terminal and as a web page, collector for four machine roles | works |
| Uploader with filter and sign-in check, release tool with a way back | works |
| Demo on invented machines, tests | works |
| Submit tool: place, split and submit jobs | planned, no code yet (`core/submit/README.md`) |
| Checks before a submission; a refusal comes with a template of the correct request | planned |
| Stage plans: the steps of a longer study and what each step waits for | planned |
| Diagnosis skill for the agent that maintains ClusterWarden | planned |

So today **no tool submits, changes or cancels a job**; the common rules cover what agents write about jobs, not yet the jobs themselves.
This version was tested with the demo and with recorded readings of a real installation. Its first run on live machines is still ahead.

Known limits: Linux only; the four machine roles are fixed; the page and the stored job descriptions are in Chinese (the page has a button for English, which leaves job
descriptions and a few labels in Chinese); all times are US Eastern time.

## The 15 MCP tools

| Tool | What it does |
|---|---|
| **Time and usage** | |
| `eta` | remaining time of one running job with an 80% interval, or the reason why there is no honest estimate |
| `limit_risk` | running jobs whose predicted end is later than their time limit |
| `limit_risk_overview` | all running jobs checked against their time limit, with the number that could not be checked |
| `usage_forecast` | forecast of the weekly usage of a Claude, Codex or Gemini account |
| **Job descriptions** | |
| `list_missing_descriptions` | jobs and resident processes on the board without a description |
| `job_sources` | the records that name one exact run, from which its description may be copied |
| `write_description` | writes the description of one run after checking it (writes) |
| `list_untranslated_descriptions` | descriptions that are not in Chinese yet |
| `write_translation` | adds the Chinese translation; every id, path and number must survive (writes) |
| `jobdesc_status` | age and coverage of the last reading, state of the description table, last audit lines |
| **Missing facts** | |
| `list_incomplete_rows` | board rows without job type, cores, memory, progress, remaining time or description |
| `request_info` | sends one line to the coordinator agent and asks for the missing facts of a row, at most one open request per row (writes) |
| `apply_info` | checks the answer and writes the declared facts to the board tables; measured values are refused (writes) |
| `close_ended_requests` | closes the requests of jobs that have ended (writes) |
| **Final check** | |
| `check_final_page` | checks the page exactly as it is uploaded: lost descriptions, missing progress, job counts, size, age; can report new problems to the coordinator (writes) |

"Writes" means tables and request files in your own board and project folders. The write tools for descriptions, translations and closing have a `dry_run`.

## Try it (no cluster needed)

You need Linux, Python 3.12 or newer and Node.js 20 or newer.

```sh
git clone <URL of this repository> clusterwarden && cd clusterwarden
python3 demo/run.py
cat demo/out/board/BOARD_zh.txt
node web/serve.mjs demo/out/deploy/worker demo/out/payload.json
```

Open `http://127.0.0.1:8787/`.
The demo runs the real collector for one minute on invented machines: `demo/bin` stands in for `ssh`, `tmux` and the other programs and prints the
data of `demo/synthetic.py`.
Nothing is contacted, and `HOME` points into the output folder, so none of your files are read.

To try the MCP server on the demo, connect your agent as below with `CLUSTERWARDEN_CONFIG` set to the full path of `demo/out/project.toml`.
The tools refuse a reading older than ten minutes, so run `demo/run.py` again shortly before.

The tests use the same demo:

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests
```

## Connect the MCP server to your agent

The server speaks MCP over stdio. The connection was tested with Claude Code; the entries for Codex and OpenCode were accepted by these programs, but a live
connection has not been tested yet. Install it once and use full paths:

```sh
cd /home/alice/clusterwarden
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

**Claude Code**

```sh
claude mcp add board --scope user -e CLUSTERWARDEN_CONFIG=/home/alice/.config/clusterwarden/project.toml -- \
  /home/alice/clusterwarden/.venv/bin/python -B /home/alice/clusterwarden/core/tools/server.py
```

For one project only, put `deploy/mcp-client.example.json` into the project as `.mcp.json` instead.

**Codex**

```sh
codex mcp add board --env CLUSTERWARDEN_CONFIG=/home/alice/.config/clusterwarden/project.toml -- \
  /home/alice/clusterwarden/.venv/bin/python -B /home/alice/clusterwarden/core/tools/server.py
```

or in `~/.codex/config.toml`:

```toml
[mcp_servers.board]
command = "/home/alice/clusterwarden/.venv/bin/python"
args = ["-B", "/home/alice/clusterwarden/core/tools/server.py"]
env = { CLUSTERWARDEN_CONFIG = "/home/alice/.config/clusterwarden/project.toml" }
```

**OpenCode** (version 2, `opencode.json`)

```json
{
  "mcp": {
    "servers": {
      "board": {
        "type": "local",
        "command": ["/home/alice/clusterwarden/.venv/bin/python", "-B", "/home/alice/clusterwarden/core/tools/server.py"],
        "environment": { "CLUSTERWARDEN_CONFIG": "/home/alice/.config/clusterwarden/project.toml" }
      }
    }
  }
}
```

In OpenCode 1 the entry `board` stands directly under `mcp`.

## How it works

```mermaid
flowchart LR
  subgraph agents [AI agents]
    direction TB
    A1[Claude Code]
    A2[Codex]
    A3[OpenCode]
  end
  subgraph control [Control machine]
    MCP["MCP server<br/>core/tools/server.py<br/>15 tools"]
    B[("Board files<br/>state, history,<br/>descriptions")]
    COL["Collector<br/>every minute"]
    UP["Uploader<br/>filter, sign-in check"]
    SUB["Submit tool<br/>(planned)"]
  end
  subgraph machines [Machines]
    direction TB
    M1[Slurm cluster]
    M2[GPU server]
    M3[WSL workstation]
  end
  agents <-->|MCP over stdio| MCP
  MCP <-->|checked reads and writes| B
  COL --> B
  COL -->|ssh, read only| machines
  MCP -.-> SUB
  SUB -.->|sbatch| machines
  B --> UP --> W["Private web page<br/>for people"]
```

Solid lines work today, dashed lines are planned. The MCP server itself opens no connection to the machines: it answers from the board files that the
collector renews every minute. The collector also reads the control machine and the tmux windows of the agents.

| Path | Content |
|---|---|
| `core/collect_board.py` | the collector: read-only probes over ssh, parsers, the terminal board, the history |
| `core/board_detail.py`, `collector.py`, `board_progress.py`, `herdr_groups.py`, `job_type.py`, `job_status_note.py` | the data of the web page: tables, agent windows, progress, kind of a job (formal run, test, script), a sentence for every failed job |
| `core/filter_board.py`, `upload.py`, `verify_access.py` | the uploader: filter, validation, sign-in check, upload |
| `core/release_board.py` | puts a change of the code or the page live, and takes it back if anything fails (`docs/RELEASE.md`) |
| `core/tools/` | the MCP server and its modules |
| `core/settings.py` | the only reader of the project configuration |
| `web/` | the Cloudflare Worker and its page, the build step, a local preview |
| `projects/example/` | an example configuration with every key explained |
| `deploy/` | examples of the private files and of the two services |
| `demo/`, `tests/` | the demo and the tests |

There are four fixed roles of machines: one shared Slurm **cluster**, one GPU **server** with its own Slurm, one Windows workstation with WSL
(**wslhost**), and the **control** machine on which this program runs.
Names, hosts, users, partitions and paths are configuration; the four roles are not.
A machine that does not answer is shown as unavailable, and the rest of the board goes on.

## Use it with your machines

1. Copy `projects/example/project.toml` to a folder outside the repository, for example `~/.config/clusterwarden/project.toml`, and fill it in.
   Set `CLUSTERWARDEN_CONFIG` to its path.
2. Set up `ssh` without a password to the cluster, the server and the WSL host.
3. Create the board folder and run one minute: `python3 core/collect_board.py once`.
   The board is `BOARD_zh.txt` in that folder. `core/collect_loop.sh` repeats it every minute;
   `deploy/clusterwarden-collect.example.service` runs the loop as a user service.
4. For the tools create two empty lock files in the board folder, `JOB_DESC_zh.tsv.lock` and `.JOB_OVERRIDES.tsv.lock`, and
   connect your agent as shown above.

The tables you may keep by hand in the board folder are all optional: `JOB_DESC_zh.tsv` (pattern, description, author, time),
`TASKS.tsv` (window, task, since, owner, state), `CORES.tsv` (host, cores, run, owner, since, state, kind) and
`WINDOWS.tsv` (window, tool, model, effort, host, note). `HOLDS_zh.tsv` (key, what it waits for, author, time) says why a job is held; the key is
`<platform>:<job id>` or `<job_prefix>_<8 hex>` for a whole package, and the page shows the text beside the held job.

An issue register can be shown on the page as well: name its SQLite file and table in the section `[issues]` of `project.toml` (see
`projects/example/project.toml` for the columns). It is opened read-only; without that section the page has no such part.

### The web page

The page needs a Cloudflare account with Workers KV and an Access application in front of the Worker.

1. Copy `deploy/ssh_hosts.example.txt`, `deploy/live.example.toml`, `deploy/hosts.example.json` and `deploy/gate.example.json` to your
   `deploy_dir` without the word `example`, and `deploy/wrangler.example.toml` to `<deploy_dir>/worker/wrangler.toml`. Fill them in.
   Write the API token (only right: edit this KV namespace) to its own file with mode 0600.
2. `python3 web/build.py <deploy_dir>/worker`, then `npx wrangler deploy` in that folder.
3. Fill in the three checksums of `gate.json`: `upload.release_digest(<deploy_dir>)` of the deployed files, the SHA-256 of `ssh_hosts.txt`, and
   `verify_access.matrix_digest` of the file written by `python3 core/verify_access.py --live --inventory hosts.json --out REDIRECTS.json`.
4. First upload: `python3 core/upload.py seed --config … --gate … --receipt … --pid …`. After that run the same with `loop --interval 120`
   (`deploy/clusterwarden-upload.example.service`).

Later changes go live with `core/release_board.py`, see `docs/RELEASE.md`.

## Progress files

A job gets a progress bar and a remaining time when it writes one small JSON file and rewrites it (temporary file, then rename) after each equal
piece of work:

```json
{
  "slurm_job": "1200_3",
  "unit": "epoch",
  "done": 40,
  "total": 120,
  "state": "running",
  "updated_at": 1767225600.0,
  "started_at": 1767218400.0,
  "stage": "training",
  "stage_no": 2,
  "stage_count": 3,
  "stage_started_at": 1767220000.0
}
```

- The file is `<key>.json`, where the key is the Slurm job id, or `<array id>_<task>`. A job with several writers uses one file per process,
  `<key>-<pid>.json`; their counts are added up.
- It lies in the folder `names.progress_dir`, in the home folder or under `cluster.work` (cluster, WSL host) or `server.data` (server), or in
  `progress/` below the job's work directory (cluster).
- It is smaller than 4096 bytes and is no link. `updated_at` is in epoch seconds. `total` may be `null` while it is unknown. The `stage` fields are
  optional: `done` and `total` then count the current stage.

`core/board_progress.py` also reads the folder layout of one existing campaign runner (`CAMPAIGN.json`, `runs/cmp-…`). Other programs do not need it.

## Security model

- **The collector only reads.** The probes run `squeue`, `sinfo`, `sacct`, `df`, `ps` and similar programs. They submit and stop nothing;
  the only file they write there is a small cache of GPU readings in `/tmp`. On the control machine the collector also asks the AI command-line programs for their
  weekly usage (no model call) and ends tmux copy mode in a window named `resboard`.
  The probes run with your own ssh rights, so give the account no more rights than it needs.
- **The page shows a filtered copy.** `filter_board.py` accepts only known sections, removes text that looks like a credential, and refuses an upload that
  contains a host name of your list or is larger than its limit.
- **Upload only behind sign-in.** Before every upload the uploader asks each page address without credentials and goes on only if every answer is a
  redirect to your sign-in page. If one address answers openly it writes a `HOLD` file and stops until a person has looked at it. The Worker itself also
  refuses a request without a sign-in.
- **What is deployed is pinned.** `gate.json` holds the checksums of the Worker files, the host list and the redirect proof, the account and the namespace. A difference
  stops the upload.
- **A release is checked and can go back.** The release tool deploys only when the sign-in answers are the same as before, and restores the previous state otherwise.
- **The tools write little.** Agents can add job descriptions, translations and declared facts about a job. Every write needs a source that names this job,
  is checked, locked and recorded in an audit table. `request_info` sends one line to the coordinator agent through your `deliver_command`. No tool submits or cancels a job.
- **Private data stays outside.** Configuration, tokens, state and host lists live in a folder outside this repository; `.gitignore` lists their names in addition.

The page and the terminal board contain job names, paths and agent names of your project. Treat them as private.

## License

MIT, see `LICENSE`.
