#!/bin/sh
# ZLO engine launcher for Cua Driver on macOS.
#
# ZLO starts this script directly (posix_spawn, never LaunchServices), so this
# process and everything it starts stay in ZLO's TCC responsibility chain: the
# Accessibility and Screen Recording grants are ZLO's, and Cua Driver never
# prompts (CUA_DRIVER_EMBEDDED=1, set in zlo-engine.json).
#
# Cua Driver's full macOS runtime (agent-cursor overlay, background hover) needs
# an AppKit main thread, which only `serve` provides; `mcp --direct` disables
# those tools. So we run Cua's documented embedded pair:
#   cua-driver serve --embedded --socket <private>   (the runtime, ZLO's grants)
#   cua-driver mcp   --embedded --socket <private>   (stdio MCP for ZLO)
# The daemon's stdin is a pipe whose only writer is the MCP process (fd 9), and
# CUA_DRIVER_PARENT_LIVENESS_STDIN=1 makes the daemon exit when that pipe
# closes, so killing the MCP process (ZLO's Stop, idle reap, SIGKILL) also ends
# the daemon. Nothing outlives the session.
set -eu

here=$(cd "$(/usr/bin/dirname "$0")" && pwd -P)
exe="$here/CuaDriver.app/Contents/MacOS/cua-driver"
run=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/zlo-cua.XXXXXX")
sock="$run/d.sock"

/usr/bin/mkfifo "$run/live"
CUA_DRIVER_PARENT_LIVENESS_STDIN=1 "$exe" serve --embedded --socket "$sock" \
  <"$run/live" >/dev/null 2>"$run/serve.log" &
daemon=$!
exec 9>"$run/live"
/bin/rm -f "$run/live"

i=0
while [ ! -S "$sock" ]; do
  if ! kill -0 "$daemon" 2>/dev/null || [ "$i" -ge 300 ]; then
    echo "zlo-cua-driver: the Cua Driver daemon did not start:" >&2
    /bin/cat "$run/serve.log" >&2 || true
    kill "$daemon" 2>/dev/null || true
    exit 1
  fi
  i=$((i + 1))
  /bin/sleep 0.05
done

exec "$exe" mcp --embedded --socket "$sock"
