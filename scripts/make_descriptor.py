#!/usr/bin/env python3
"""Write the ZLO engine descriptor and SHA256SUMS for a release.

    make_descriptor.py <dist_dir> <tag> [<owner/repo>]

Reads every zlo-cua-driver-*.zip in <dist_dir> (and its .build.json), and writes
  <dist_dir>/cua-driver.json   the descriptor for ZLO's engines/ directory
  <dist_dir>/SHA256SUMS        checksums of every zip
The URLs point at the GitHub release <tag> of <owner/repo>.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORDER = ["macos-arm64", "macos-x86_64", "linux-x86_64", "linux-arm64", "windows-x86_64", "windows-arm64"]


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    dist, tag = Path(sys.argv[1]), sys.argv[2]
    repo = sys.argv[3] if len(sys.argv) > 3 else "RiklloD/zlo-cua-driver"
    config = json.loads((ROOT / "packaging" / "engine.json").read_text(encoding="utf-8"))
    assets: dict[str, dict] = {}
    sums: list[str] = []
    for zip_path in sorted(dist.glob("zlo-cua-driver-*.zip")):
        platform = next(p for p in ORDER if zip_path.name.endswith(f"-{p}.zip"))
        digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        info_path = dist / f"{zip_path.name}.build.json"
        if info_path.exists():
            recorded = json.loads(info_path.read_text(encoding="utf-8"))["sha256"]
            if recorded != digest:
                raise SystemExit(f"{zip_path.name}: sha256 changed since it was built")
        assets[platform] = {
            "url": f"https://github.com/{repo}/releases/download/{tag}/{zip_path.name}",
            "sha256": digest,
        }
        sums.append(f"{digest}  {zip_path.name}")
    descriptor = {
        "engine": config["engine"],
        "name": config["name"],
        "summary": config["summary"],
        "source": f"https://github.com/{repo}",
        "release": tag,
        "assets": {p: assets[p] for p in ORDER if p in assets},
        "hosts": ["github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"],
    }
    (dist / "cua-driver.json").write_text(json.dumps(descriptor, indent=2) + "\n", encoding="utf-8")
    (dist / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    missing = [p for p in ORDER if p not in assets]
    print(json.dumps(descriptor, indent=2))
    if missing:
        print(f"WARNING: no package for {', '.join(missing)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
