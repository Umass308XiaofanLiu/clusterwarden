# Releasing a change of the board

`core/release_board.py` puts a change live in one command and takes it back if anything fails.
Use it for every change of `core/` or of the page. Do not copy files into the installed folders and do not run `wrangler deploy` by hand.

Two folders are live, both named in your `project.toml`:

| Folder | Key | Content |
|---|---|---|
| code folder | `release.code_dir` | an installed copy of `core/`; the two services and the board tools run it |
| deploy folder | `paths.deploy_dir` | the private files of the uploader and `worker/`, the deployed page |

## First installation

```sh
L=~/.local/lib/clusterwarden/live
mkdir -p $L && git archive <tag> core | tar -x -C $L
```

Point the services (`deploy/*.example.service`) and the board tools (`deploy/mcp-client.example.json`) at this copy, and make the first upload as the
README describes.

## Stage and release

```sh
export CLUSTERWARDEN_CONFIG=~/.config/clusterwarden/project.toml
S=$(mktemp -d)
git archive <tag> core | tar -x -C $S
python3 web/build.py $S/deploy/worker
python3 -B core/release_board.py --staged $S --dry-run      # shows the plan, touches nothing live
python3 -B core/release_board.py --staged $S
```

You may stage only some files; a staged file that equals the live one is skipped.
The private files of the deploy folder (`gate.json`, `hosts.json`, `live.toml`, `state.json`, …) cannot be staged.
Tests of the page may be added as `$S/tests/*.test.mjs`; they import `../worker/page.mjs`.

`--staged-board PATH` checks a board written by the staged collector with the staged uploader before anything is touched.
Use it when the sections of the board or their help texts change.
Exit codes: 0 released; 1 failed and taken back, or failed before anything was touched; 2 refused, nothing changed; 3 the way back failed, act by hand.

## What it does

1. Compares the staged with the live files.
2. Checks offline: syntax, a trial build of the Worker, the page tests, the current or the staged board against the staged uploader, the size limit, and that
   `wrangler.toml` still names the namespace and host of `gate.json`.
3. Saves the live files to `release.archive_dir/<date>/board_release_<time>/`, with a log.
4. Stops the uploader service.
5. Installs the files, and deploys the Worker if a Worker file changed.
6. Writes the new checksums and the Worker version into `gate.json` and `hosts.json`, asks every page address without credentials, and goes on only if
   every answer is the same redirect to the sign-in page as before. Then it renews the proof and the receipt.
7. Waits for fresh boards (two if the collector changed), starts the uploader, and waits for its `success` line.
8. On any failure: restores the files and the previous Worker version, checks the sign-in again, starts the uploader and waits for `success`.

The page is not updated while the uploader is stopped, a few minutes with a Worker deploy.
The collector service starts the installed code anew every minute. Restart it by hand only when `collect_loop.sh` itself changed. Agents must
restart the board tools to get a new version of them.

## Manual recovery

Only after exit code 3. The log names the backup folder; it has the layout of a staged folder.
Copy the files back, run `npx wrangler rollback <version>` in `worker/` (the version is in the saved `gate.json`), run
`python3 core/verify_access.py --live --inventory hosts.json --out REDIRECTS.json`, check that `verify_access.matrix_digest` of the result equals
`redirect_proof_sha256` in `gate.json`, and start the uploader service.
