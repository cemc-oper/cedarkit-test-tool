#!/usr/bin/env bash
# Publish a checked, immutable test-data release.
#
# Usage: scripts/upload_release.sh <tag> <manifest> <notes> <asset> [asset ...]
# Example:
#   scripts/upload_release.sh v2026.9.0 build/manifest.json \
#     release/notes-v2026.9.0.md build/ifs_*.grib2
set -euox pipefail

if [ $# -lt 4 ]; then
    echo "usage: $0 <tag> <manifest> <notes> <asset> [asset ...]" >&2
    exit 2
fi
TAG="$1"
MANIFEST="$2"
NOTES="$3"
shift 3

case "$TAG" in
    v[0-9]*.[0-9]*.[0-9]*) ;;
    *) echo "tag must use v<year>.<month>.<revision>: $TAG" >&2; exit 2 ;;
esac
if [ ! -f "$MANIFEST" ] || [ ! -f "$NOTES" ]; then
    echo "manifest or release notes do not exist" >&2
    exit 2
fi
if gh release view "$TAG" >/dev/null 2>&1; then
    echo "refusing to overwrite existing release $TAG" >&2
    exit 2
fi

python3 - "$TAG" "$MANIFEST" "$@" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

tag, manifest_path, *asset_paths = sys.argv[1:]
manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
if manifest.get("dataset_version") != tag:
    raise SystemExit(f"manifest dataset_version must be {tag!r}")
if manifest.get("generator_commit") in {None, "", "unknown", "PENDING_COMMIT"}:
    raise SystemExit("manifest generator_commit must be the reviewed release commit")
paths = [Path(path) for path in asset_paths]
if any(not path.is_file() for path in paths):
    raise SystemExit("every release asset must exist")
if len({path.name for path in paths}) != len(paths):
    raise SystemExit("duplicate release asset name")
expected = manifest["assets"]
if {path.name for path in paths} != {asset["file"] for asset in expected.values()}:
    raise SystemExit("release GRIB filenames do not exactly match the manifest")
for path in paths:
    asset = next(asset for asset in expected.values() if asset["file"] == path.name)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != asset["sha256"] or path.stat().st_size != asset["size_bytes"]:
        raise SystemExit(f"{path}: checksum or size differs from manifest")
PY

gh release create "$TAG" "$MANIFEST" "$@" \
    --title "$TAG" \
    --notes-file "$NOTES"
