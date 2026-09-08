# Release approval checklist

This checklist is for a maintainer. None of these commands are run automatically.

1. Fill in `release/notes.md` for the intended `<tag>` and confirm the tag does not already
   exist. Each release must include every declared GRIB2 asset and `manifest.json`.
2. Generate and validate a complete candidate from the reviewed commit:

   ```bash
   uv run python scripts/generate_ifs.py --all --output-dir build-candidate
   uv run python scripts/validate_assets.py \
     --contract contracts/asset-contract.yaml \
     --assets-dir build-candidate --manifest build-candidate/manifest.json \
     --dataset-version <tag> --generator-commit "$(git rev-parse HEAD)" \
     --generated-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
   uv run python scripts/validate_assets.py \
     --contract contracts/asset-contract.yaml \
     --assets-dir build-candidate --manifest build-candidate/manifest.json --check
   uv run pytest
   ```

3. Confirm the manifest contains all variants and that filenames, checksums, sizes and header
   coverage match `release/notes.md`.
4. Create and push the reviewed tag manually, then upload the complete release:

   ```bash
   git commit ...
   git tag <tag>
   git push origin main <tag>
   scripts/upload_release.sh <tag> build-candidate/manifest.json \
     release/notes.md build-candidate/ifs_*.grib2
   ```

5. Download every asset and `manifest.json` afresh and compare SHA-256 values. Only then may
   downstream consumers pin to the new tag.
