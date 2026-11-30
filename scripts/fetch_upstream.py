#!/usr/bin/env python3
"""Download the pinned Cua Driver release assets and verify them.

    fetch_upstream.py <out_dir> [--asset KEY ...] [--no-cosign]

For each asset (all of packaging/engine.json's upstream.assets by default):
  1. downloads it, its .sigstore.json bundle, SHA256SUMS and SHA256SUMS.sigstore.json
     from https://github.com/<repo>/releases/download/<tag>/;
  2. verifies both sigstore bundles with `cosign verify-blob`, pinned to the
     upstream release workflow identity (keyless, GitHub Actions OIDC);
  3. checks that the asset's SHA-256 equals both the SHA256SUMS line and the pin
     in engine.json.

Any mismatch exits non-zero. --no-cosign skips step 2 (local experiments only;
CI never passes it).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path) -> None:
    if dest.exists():
        return
    tmp = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "zlo-cua-driver-packager"})
    with urllib.request.urlopen(request, timeout=300) as response, tmp.open("wb") as out:
        shutil.copyfileobj(response, out)
    tmp.rename(dest)


def cosign_verify(blob: Path, upstream: dict) -> None:
    bundle = blob.with_name(blob.name + ".sigstore.json")
    result = subprocess.run(
        [
            "cosign", "verify-blob",
            "--bundle", str(bundle),
            "--certificate-identity", upstream["signer_identity"],
            "--certificate-oidc-issuer", upstream["signer_issuer"],
            str(blob),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"cosign verification FAILED for {blob.name}:\n{result.stdout}{result.stderr}")
    print(f"  sigstore OK  {blob.name}")


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(args[0])
    use_cosign = "--no-cosign" not in args
    wanted = [args[i + 1] for i, a in enumerate(args) if a == "--asset"]
    config = json.loads((ROOT / "packaging" / "engine.json").read_text(encoding="utf-8"))
    upstream = config["upstream"]
    base = f"https://github.com/{upstream['repo']}/releases/download/{upstream['tag']}/"
    out.mkdir(parents=True, exist_ok=True)

    for name in ["SHA256SUMS", "SHA256SUMS.sigstore.json"]:
        download(base + name, out / name)
    if use_cosign:
        cosign_verify(out / "SHA256SUMS", upstream)
    sums = {}
    for line in (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, filename = line.split(None, 1)
            sums[filename.strip().lstrip("*")] = digest.lower()

    keys = wanted or list(upstream["assets"])
    for key in keys:
        asset = upstream["assets"][key]
        name = asset["name"]
        print(f"{key}: {name}")
        download(base + name, out / name)
        download(base + name + ".sigstore.json", out / (name + ".sigstore.json"))
        if use_cosign:
            cosign_verify(out / name, upstream)
        actual = sha256(out / name)
        if sums.get(name) != actual:
            raise SystemExit(f"{name}: sha256 {actual} does not match SHA256SUMS ({sums.get(name)})")
        if asset["sha256"] != actual:
            raise SystemExit(f"{name}: sha256 {actual} does not match the pin in engine.json ({asset['sha256']})")
        print(f"  sha256 OK    {actual}")
    if not use_cosign:
        print("WARNING: sigstore signatures were NOT verified (--no-cosign)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
