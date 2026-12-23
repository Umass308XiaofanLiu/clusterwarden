#!/bin/bash
# The collector as a service: one board every minute, for ever.   usage: CLUSTERWARDEN_CONFIG=... collect_loop.sh
set -u
core_dir=$(cd -- "$(dirname -- "$0")" && pwd)
board_dir=$(PYTHONPATH=$core_dir python3 -B -c 'import settings; print(settings.BOARD_DIR)') || exit 1
cd "$board_dir" || exit 1
# systemd's PATH has neither node nor codex; without them the Codex quota
# probe fails silently and the web card shows the reading as stale.
for d in "$HOME"/.nvm/versions/node/*/bin; do [ -x "$d/node" ] && node_bin=$d; done
export PATH="${node_bin:+$node_bin:}$HOME/.npm-global/bin:$PATH"
while true; do
    python3 -B "$core_dir/collect_board.py" once "$board_dir" >> "$board_dir/resboard_loop.log" 2>&1
    now=$(date +%s)
    # Every minute, 30 s before the minute, so the two-minute upload on the
    # even minute always finds data at most about 30 s old.
    next_start=$(( ( (now + 30) / 60 + 1 ) * 60 - 30 ))
    sleep "$((next_start - now))"
done
