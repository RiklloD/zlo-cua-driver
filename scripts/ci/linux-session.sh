#!/usr/bin/env bash
# Run a command inside a throwaway X11 desktop session for CI: Xvfb, a D-Bus
# session bus (we are already under dbus-run-session) and the AT-SPI bus.
# The engine gets the scrubbed ZLO environment plus the display variables
# named in ZLO_CLIENT_PASS_ENV (see README, "Proposed spec changes").
set -euo pipefail
export DISPLAY=:99
Xvfb :99 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
for _ in $(seq 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
export XDG_SESSION_TYPE=x11 NO_AT_BRIDGE=0 GTK_MODULES=gail:atk-bridge
/usr/libexec/at-spi-bus-launcher --launch-immediately >/tmp/atspi.log 2>&1 &
sleep 1
export ZLO_CLIENT_PASS_ENV=DISPLAY,DBUS_SESSION_BUS_ADDRESS,XDG_RUNTIME_DIR,XDG_SESSION_TYPE
exec "$@"
