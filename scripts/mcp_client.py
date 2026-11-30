#!/usr/bin/env python3
"""Minimal stdio MCP client that starts an engine package the way ZLO does.

Standard library only, so it runs on every CI runner.

    mcp_client.py catalog <package_dir> <out.json>
        initialize + tools/list (all pages), written as
        {"instructions": ..., "tools": [...]} with the tools verbatim.

    mcp_client.py calls <package_dir> <calls.json> <out_dir>
        initialize, then each {"name", "arguments"} in calls.json as a
        tools/call. Text parts go to stdout, image parts to <out_dir>.
        A call may reference an earlier result with "$prev.<dotted.path>"
        string values, resolved against the previous structuredContent.

The child gets the scrubbed environment from ENGINE_PACKAGE.md plus the
package's launch.env, nothing else, except variables named in
ZLO_CLIENT_PASS_ENV (comma separated) for platforms where the spec's
allowlist is not enough (see README, "Proposed spec changes").
"""

from __future__ import annotations

import base64
import json
import os
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path

SCRUBBED_KEEP = ["HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG", "LANGUAGE"]
WINDOWS_KEEP = ["SystemRoot", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"]


def scrubbed_env(launch_env: dict[str, str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in SCRUBBED_KEEP:
        if key in os.environ:
            env[key] = os.environ[key]
    for key, value in os.environ.items():
        if key.startswith("LC_"):
            env[key] = value
    if platform.system() == "Windows":
        for key in WINDOWS_KEEP:
            if key in os.environ:
                env[key] = os.environ[key]
    for key in filter(None, os.environ.get("ZLO_CLIENT_PASS_ENV", "").split(",")):
        if key in os.environ:
            env[key] = os.environ[key]
    env.update(launch_env)
    return env


class Engine:
    def __init__(self, package: Path, timeout: float = 120.0) -> None:
        manifest = json.loads((package / "zlo-engine.json").read_text(encoding="utf-8"))
        launch = manifest["launch"]
        exe = package / launch["executable"]
        self.timeout = timeout
        self.proc = subprocess.Popen(
            [str(exe), *launch.get("args", [])],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=scrubbed_env(launch.get("env", {})),
            cwd=str(package),
        )
        self.next_id = 0
        self.stderr_lines: list[str] = []
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _drain_stderr(self) -> None:
        assert self.proc.stderr is not None
        for raw in self.proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip()
            self.stderr_lines.append(line)
            if os.environ.get("ZLO_CLIENT_STDERR"):
                print(f"[engine] {line}", file=sys.stderr)

    def send(self, message: dict) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def request(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        rid = self.next_id
        message = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        assert self.proc.stdout is not None
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            raw = self.proc.stdout.readline()
            if not raw:
                tail = "\n".join(self.stderr_lines[-20:])
                raise RuntimeError(f"engine exited (code {self.proc.poll()}) during {method}\n{tail}")
            raw = raw.strip()
            if not raw:
                continue
            reply = json.loads(raw)
            if reply.get("id") == rid and ("result" in reply or "error" in reply):
                if "error" in reply:
                    raise RuntimeError(f"{method} failed: {json.dumps(reply['error'])}")
                return reply["result"]
            # Server requests/notifications are ignored; answer pings.
            if reply.get("method") == "ping" and "id" in reply:
                self.send({"jsonrpc": "2.0", "id": reply["id"], "result": {}})
        raise TimeoutError(f"{method} timed out after {self.timeout}s")

    def initialize(self) -> dict:
        result = self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "zlo-engine-packager", "version": "1"},
            },
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def list_tools(self) -> list[dict]:
        tools: list[dict] = []
        cursor = None
        while True:
            result = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools", []))
            cursor = result.get("nextCursor")
            if not cursor:
                return tools

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def cmd_catalog(package: Path, out: Path) -> None:
    engine = Engine(package)
    try:
        init = engine.initialize()
        tools = engine.list_tools()
    finally:
        engine.close()
    catalog = {"instructions": init.get("instructions", ""), "tools": tools}
    out.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    server = init.get("serverInfo", {})
    print(f"{server.get('name')} {server.get('version')}: {len(tools)} tools -> {out}")


def resolve(value, prev):
    if isinstance(value, str) and value.startswith("$prev."):
        node = prev
        for part in value[len("$prev."):].split("."):
            node = node[int(part)] if isinstance(node, list) else node[part]
        return node
    if isinstance(value, dict):
        return {k: resolve(v, prev) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, prev) for v in value]
    return value


def cmd_calls(package: Path, calls_file: Path, out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    calls = json.loads(calls_file.read_text(encoding="utf-8"))
    engine = Engine(package)
    failures = 0
    try:
        init = engine.initialize()
        print(f"initialized: {init.get('serverInfo')}")
        prev: dict = {}
        for index, call in enumerate(calls):
            args = resolve(call.get("arguments", {}), prev)
            started = time.monotonic()
            result = engine.request("tools/call", {"name": call["name"], "arguments": args})
            elapsed = time.monotonic() - started
            images = 0
            print(f"\n=== [{index}] {call['name']} {json.dumps(args)} ({elapsed:.2f}s) isError={result.get('isError', False)}")
            for part_no, part in enumerate(result.get("content", [])):
                if part.get("type") == "text":
                    text = part["text"]
                    limit = int(os.environ.get("ZLO_CLIENT_TEXT_LIMIT", "3000"))
                    print(text if len(text) <= limit else text[:limit] + f"\n... ({len(text)} chars)")
                elif part.get("type") == "image":
                    images += 1
                    ext = "png" if part.get("mimeType") == "image/png" else "jpg"
                    path = out_dir / f"{index:02d}-{call['name']}-{part_no}.{ext}"
                    path.write_bytes(base64.b64decode(part["data"]))
                    print(f"[image {part.get('mimeType')} {path.stat().st_size} bytes -> {path}]")
                else:
                    print(f"[{part.get('type')} part]")
            print(f"--- images: {images}")
            if result.get("isError"):
                failures += 1
            prev = result.get("structuredContent") or {}
            (out_dir / f"{index:02d}-{call['name']}.json").write_text(
                json.dumps({k: v for k, v in result.items() if k != "content"}, indent=2), encoding="utf-8"
            )
    finally:
        engine.close()
    return failures


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) >= 4 and sys.argv[1] == "catalog":
        cmd_catalog(Path(sys.argv[2]).resolve(), Path(sys.argv[3]))
        return 0
    if len(sys.argv) >= 5 and sys.argv[1] == "calls":
        return 1 if cmd_calls(Path(sys.argv[2]).resolve(), Path(sys.argv[3]), Path(sys.argv[4])) else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
