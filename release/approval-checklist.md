# Release approval checklist: v2026.9.0

This checklist is for a maintainer. None of these commands are run automatically.

1. Review `notes-v2026.9.0.md`; confirm `v2026.9.0` does not already exist and no planned
   asset name occurs in `v2026.8.1`.
2. Generate and validate the final candidate from the reviewed commit:

   ```bash
   uv run python scripts/generate_ifs.py --all --output-dir build-candidate
   uv run python scripts/validate_assets.py \
     --contract ../../doc/2026-09-cedarkit-test-data-expansion/asset-contract.yaml \
     --assets-dir build-candidate --manifest build-candidate/manifest.json \
     --dataset-version v2026.9.0 --generator-commit "$(git rev-parse HEAD)" \
     --generated-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
   uv run python scripts/validate_assets.py \
     --contract ../../doc/2026-09-cedarkit-test-data-expansion/asset-contract.yaml \
     --assets-dir build-candidate --manifest build-candidate/manifest.json --check
   ```

3. Confirm the manifest has the reviewed commit, `v2026.9.0`, five assets and the checksums in
   the release notes. Run the full source tests before committing.
4. Create and push the reviewed tag manually, then publish:

   ```bash
   git commit ...
   git tag v2026.9.0
   git push origin main v2026.9.0
   scripts/upload_release.sh v2026.9.0 build-candidate/manifest.json \
     release/notes-v2026.9.0.md build-candidate/ifs_*.grib2
   ```

5. Verify the release has exactly five `.grib2` files and `manifest.json`; download it afresh
   and compare SHA-256. Only then may TD-10 pin reki to its URL.

Rollback: do not replace or delete an immutable uploaded asset. Before publication, discard
`build-candidate` on failure. After publication, mark a bad release superseded and issue a new
tag with new filenames and manifest.
