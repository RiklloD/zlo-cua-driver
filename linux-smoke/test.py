#!/usr/bin/env python3
"""Linux smoke test of a published engine package, over MCP stdio.

    test.py <package_dir>

Starts the package exactly as its zlo-engine.json says (working directory at
the package root, ZLO's scrubbed environment plus launch.env; see
scripts/mcp_client.py), then checks that list_windows finds GNOME Calculator,
get_window_state returns an accessibility tree, and a click on the "7" button
changes the display, read back with a fresh get_window_state.
Exit code 0 only when all of that holds.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from mcp_client import Engine  # noqa: E402


def text_of(result: dict) -> str:
    return "\n".join(p.get("text", "") for p in result.get("content", []) if p.get("type") == "text")


def main() -> int:
    package = Path(sys.argv[1]).resolve()
    manifest = json.loads((package / "zlo-engine.json").read_text(encoding="utf-8"))
    print(f"package {manifest['version']} {manifest['platform']}: launch {manifest['launch']}")
    engine = Engine(package, timeout=60)
    ok = True

    def call(tool: str, **args) -> dict:
        result = engine.request("tools/call", {"name": tool, "arguments": args})
        images = [p.get("mimeType") for p in result.get("content", []) if p.get("type") == "image"]
        print(f"\n=== {tool} {json.dumps(args)} isError={result.get('isError', False)} images={images}")
        print(text_of(result)[:2500])
        return result

    try:
        init = engine.initialize()
        print(f"initialize: {init.get('serverInfo')}")
        hidden = {"get_config", "set_config", "health_report", "set_agent_cursor"}
        listed = {t["name"] for t in engine.list_tools()}
        print(f"tools/list: {len(listed)} tools")

        windows = []
        for _ in range(10):
            res = call("list_windows")
            windows = [w for w in (res.get("structuredContent") or {}).get("windows", [])
                       if "calculator" in (w.get("app_name", "") + w.get("title", "")).lower()]
            if windows:
                break
            time.sleep(1)
        if not windows:
            print("FAIL: list_windows did not find Calculator")
            return 1
        pid, wid = windows[0]["pid"], windows[0]["window_id"]
        print(f"PASS list_windows: Calculator pid={pid} window_id={wid}")

        state = call("get_window_state", pid=pid, window_id=wid)
        sc = state.get("structuredContent") or {}
        tree = sc.get("tree_markdown", "")
        rows = re.findall(r"^\s*- \[\d+\]", tree, re.M)
        print(f"{'PASS' if rows else 'FAIL'} get_window_state: {len(rows)} addressable rows, "
              f"elements={sc.get('element_count')}, degraded={sc.get('degraded_reason')}")
        ok &= bool(rows)
        before = call("get_window_state", pid=pid, window_id=wid, query="7", include_screenshot=False)
        bsc = before.get("structuredContent") or {}
        snap = bsc.get("snapshot_id")
        m = re.search(r"\[(\d+)\] \S*[Bb]utton[^\n]*\b7\b", bsc.get("tree_markdown", ""))
        if not m:
            print("FAIL: no button 7 in the tree")
            return 1
        call("click", element_token=f"{snap}:{m.group(1)}")
        # The click returns as soon as it is delivered; the app may redraw later.
        clicked = False
        for _ in range(10):
            after = call("get_window_state", pid=pid, window_id=wid, include_screenshot=False)
            clicked = 'value="7"' in after.get("structuredContent", {}).get("tree_markdown", "")
            if clicked:
                break
            time.sleep(0.3)
        print(f"{'PASS' if clicked else 'FAIL'} click on button 7: display reads 7 (fresh read)")
        call("type_text", pid=pid, window_id=wid, text="+1")
        final = call("get_window_state", pid=pid, window_id=wid, since="latest", include_screenshot=False)
        typed = 'value="7+1"' in text_of(final)
        print(f"{'PASS' if typed else 'FAIL'} type_text \"+1\": display reads 7+1 (since:\"latest\" diff)")
        ok &= clicked and typed
        print(f"hidden tools still callable on the engine itself (ZLO filters by catalog): "
              f"{sorted(hidden & listed)}")
    finally:
        engine.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
