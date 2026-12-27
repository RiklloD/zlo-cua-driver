#!/usr/bin/env python3
"""Smoke-test a built package on a CI runner: start it the way ZLO does, then
call harmless tools and check that a screenshot comes back as MCP image content.

    smoke.py <package_dir> [<pid> <window_id> | --launch-notepad]

Writes a Markdown summary to $GITHUB_STEP_SUMMARY when set. Exit code 1 when
the engine fails to start or answer; tool-level problems are reported, not fatal,
because hosted runners differ from a real desktop (see README).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_client import Engine  # noqa: E402


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    package = Path(sys.argv[1]).resolve()
    rows: list[str] = []
    engine = Engine(package, timeout=60)
    try:
        init = engine.initialize()
        rows.append(f"| initialize | ok | {init.get('serverInfo')} |")

        def call(tool: str, **args):
            started = time.monotonic()
            result = engine.request("tools/call", {"name": tool, "arguments": args})
            took = time.monotonic() - started
            parts = result.get("content", [])
            images = [p for p in parts if p.get("type") == "image"]
            text = " ".join(p.get("text", "") for p in parts if p.get("type") == "text")
            text = text.replace("\n", " ").replace("|", "/")[:160]
            mark = "error" if result.get("isError") else "ok"
            extra = f" · {len(images)} image(s) {images[0].get('mimeType')}" if images else ""
            rows.append(f"| {tool} | {mark} ({took:.2f}s){extra} | {text} |")
            return result

        call("health_report")
        call("get_desktop_state", metadata_only="display")
        windows = call("list_windows").get("structuredContent", {}).get("windows", [])
        target = None
        if len(sys.argv) >= 4 and sys.argv[2].isdigit():
            target = {"pid": int(sys.argv[2]), "window_id": int(sys.argv[3])}
        elif "--launch-notepad" in sys.argv:
            # Win11 Notepad is a packaged app: launch_app may not know the pid
            # that owns its window, so find the window by app name.
            call("launch_app", name="notepad")
            for _ in range(10):
                wins = call("list_windows", app="Notepad").get("structuredContent", {}).get("windows", [])
                if wins:
                    target = {"pid": wins[0]["pid"], "window_id": wins[0]["window_id"]}
                    break
                time.sleep(1)
        if target is None and windows:
            target = {"pid": windows[0]["pid"], "window_id": windows[0]["window_id"]}
        if target:
            state = call("get_window_state", **target, max_elements=40)
            snap = state.get("structuredContent", {}).get("snapshot_id")
            rows.append(f"| (screenshot) | {'present' if any(p.get('type') == 'image' for p in state.get('content', [])) else 'MISSING'} | snapshot {snap} |")
    finally:
        engine.close()
    table = "| call | result | detail |\n|---|---|---|\n" + "\n".join(rows) + "\n"
    print(table)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"### Smoke test: {package.name}\n\n{table}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
