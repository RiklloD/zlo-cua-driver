#!/usr/bin/env bash
# Sign an engine release for ZLO and publish it.
#
#   scripts/sign-release.sh <tag>
#
# CI builds the packages and uploads them as a *draft* release, which ZLO
# never sees. This script, run on the signer's own machine, is the step that
# makes a release real:
#
#   1. downloads the release's ZLO descriptor (<engine>.json) and SHA256SUMS;
#   2. checks the descriptor names this repository and this tag, that every
#      package it lists is an asset of this release, and that each package's
#      SHA-256 matches SHA256SUMS;
#   3. asks you to confirm, then signs "zlo.engine_descriptor.v1\n" followed by
#      the descriptor's exact bytes with your Ed25519 key, and checks the
#      signature;
#   4. uploads <engine>.json.sig and publishes the draft as the latest release.
#
# ZLO offers an update only when that signature verifies against a public key
# compiled into ZLO (`signing_keys` in its engines/<engine>.json), so the
# private key must never be on GitHub.
#
# Key: $ZLO_SIGNING_KEY, default ~/.config/zlo-signing/engine-release-ed25519.pem
# (`openssl genpkey -algorithm ed25519`). Needs gh (signed in), python3, xxd,
# and OpenSSL 3 or newer (macOS's LibreSSL cannot sign Ed25519 raw input:
# `brew install openssl`).

set -euo pipefail

tag="${1:-}"
if [[ -z "$tag" || "$tag" == -* ]]; then
  echo "usage: $0 <tag>" >&2
  exit 2
fi
key="${ZLO_SIGNING_KEY:-$HOME/.config/zlo-signing/engine-release-ed25519.pem}"
context='zlo.engine_descriptor.v1'

openssl=""
for candidate in "${OPENSSL:-}" /opt/homebrew/bin/openssl /usr/local/opt/openssl@3/bin/openssl openssl; do
  [[ -n "$candidate" ]] || continue
  if version="$("$candidate" version 2>/dev/null)" && [[ "$version" =~ ^OpenSSL\ ([3-9]|[1-9][0-9]) ]]; then
    openssl="$candidate"
    break
  fi
done
if [[ -z "$openssl" ]]; then
  echo "OpenSSL 3 or newer is needed (macOS: brew install openssl)." >&2
  exit 1
fi
if [[ ! -r "$key" ]]; then
  echo "No signing key at $key (set ZLO_SIGNING_KEY)." >&2
  exit 1
fi
if [[ "$(stat -f %Lp "$key" 2>/dev/null || stat -c %a "$key")" != 600 ]]; then
  echo "$key must be readable by you only: chmod 600 \"$key\"" >&2
  exit 1
fi

repo="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

gh release view "$tag" --repo "$repo" --json isDraft,assets > "$work/release.json"
descriptor="$(python3 -I - "$work/release.json" <<'PY'
import json, re, sys
assets = [a["name"] for a in json.load(open(sys.argv[1]))["assets"]]
found = [n for n in assets if re.fullmatch(r"[a-z0-9-]+\.json", n) and not n.startswith("catalog-")]
if len(found) != 1:
    sys.exit(f"expected one <engine>.json asset, found {found}")
print(found[0])
PY
)"
engine="${descriptor%.json}"
gh release download "$tag" --repo "$repo" -p "$descriptor" -p SHA256SUMS -D "$work"

python3 -I - "$work/$descriptor" "$work/SHA256SUMS" "$work/release.json" "$repo" "$tag" "$engine" <<'PY'
import json, sys
desc_path, sums_path, release_path, repo, tag, engine = sys.argv[1:]
desc = json.load(open(desc_path))
assets = {a["name"] for a in json.load(open(release_path))["assets"]}
sums = {}
for line in open(sums_path):
    parts = line.split()
    if len(parts) == 2:
        sums[parts[1].lstrip("*")] = parts[0].lower()
problems = []
source = f"https://github.com/{repo}"
if desc.get("engine") != engine:
    problems.append(f"engine is {desc.get('engine')!r}, not {engine!r}")
if desc.get("source") != source:
    problems.append(f"source is {desc.get('source')!r}, not {source!r}")
if desc.get("release") != tag:
    problems.append(f"release is {desc.get('release')!r}, not {tag!r}")
if "signing_keys" in desc:
    problems.append("a release descriptor must not carry signing_keys")
prefix = f"{source}/releases/download/{tag}/"
platforms = desc.get("assets") or {}
if not platforms:
    problems.append("no packages listed")
for platform, asset in sorted(platforms.items()):
    url, sha = asset.get("url", ""), asset.get("sha256", "")
    name = url[len(prefix):] if url.startswith(prefix) else None
    if not name or "/" in name:
        problems.append(f"{platform}: {url} is not a file of this release")
    elif name not in assets:
        problems.append(f"{platform}: {name} is not uploaded to this release")
    elif sums.get(name) != sha:
        problems.append(f"{platform}: sha256 does not match SHA256SUMS for {name}")
if problems:
    sys.exit("refusing to sign:\n  " + "\n  ".join(problems))
print(f"{engine} {tag} from {source}")
for platform, asset in sorted(platforms.items()):
    print(f"  {platform:15} {asset['sha256']}  {asset['url'][len(prefix):]}")
PY

pubkey="$("$openssl" pkey -in "$key" -pubout -outform DER | tail -c 32 | xxd -p -c 64)"
draft="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["isDraft"])' "$work/release.json")"
echo "Signing key: $pubkey"
echo "(ZLO must list this key in engines/$engine.json signing_keys.)"
if [[ "$draft" == True ]]; then
  prompt="Sign and publish $engine $tag as the latest release? [y/N] "
else
  prompt="$tag is already published; sign it anyway? [y/N] "
fi
read -r -p "$prompt" answer
[[ "$answer" == y || "$answer" == Y ]] || { echo "Nothing signed."; exit 1; }

{ printf '%s\n' "$context"; cat "$work/$descriptor"; } > "$work/message"
"$openssl" pkeyutl -sign -inkey "$key" -rawin -in "$work/message" -out "$work/sig.bin"
"$openssl" pkey -in "$key" -pubout -out "$work/pub.pem"
"$openssl" pkeyutl -verify -pubin -inkey "$work/pub.pem" -rawin -in "$work/message" -sigfile "$work/sig.bin" >/dev/null
xxd -p -c 128 "$work/sig.bin" > "$work/$descriptor.sig"

gh release upload "$tag" "$work/$descriptor.sig" --repo "$repo" --clobber
if [[ "$draft" == True ]]; then
  gh release edit "$tag" --repo "$repo" --draft=false --latest
  echo "Published $tag. ZLO offers it on the next Plugins check (within an hour)."
else
  echo "Signed $tag."
fi
