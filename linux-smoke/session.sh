#!/usr/bin/env bash
# Inside the container: an X11 desktop session with the accessibility bus, a
# GTK app, then the MCP test. Runs under dbus-run-session (see run.sh).
set -euo pipefail
export DISPLAY=:99 XDG_SESSION_TYPE=x11 XDG_RUNTIME_DIR=/tmp/xdg
mkdir -p -m 700 "$XDG_RUNTIME_DIR"
Xvfb :99 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
for _ in $(seq 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
# The AT-SPI bus. Set SMOKE_NO_ATSPI=1 to leave it to D-Bus activation.
if [ -z "${SMOKE_NO_ATSPI:-}" ]; then
  /usr/libexec/at-spi-bus-launcher --launch-immediately >/tmp/atspi.log 2>&1 &
  sleep 1
fi
# GTK 4 without a GPU: render with cairo.
GSK_RENDERER=cairo gnome-calculator >/tmp/app.log 2>&1 &
sleep 3
# The engine gets ZLO's scrubbed environment: on Linux that keeps exactly these
# session variables (ENGINE_PACKAGE.md), passed through mcp_client.py.
export ZLO_CLIENT_PASS_ENV=DISPLAY,WAYLAND_DISPLAY,XAUTHORITY,XDG_RUNTIME_DIR,XDG_SESSION_TYPE,XDG_CURRENT_DESKTOP,DBUS_SESSION_BUS_ADDRESS
exec python3 -I /smoke/linux-smoke/test.py /pkg
