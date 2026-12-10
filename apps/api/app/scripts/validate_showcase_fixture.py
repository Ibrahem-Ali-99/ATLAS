"""Validate showcase fixture integrity for CI."""

# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[4]
_FIXTURES = _ROOT / "showcase" / "fixtures"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    snapshot_path = _FIXTURES / "snapshot.json"
    manifest_path = _FIXTURES / "manifest.json"
    inventory_path = _FIXTURES / "api-inventory.json"
    for path in (snapshot_path, manifest_path, inventory_path):
        if not path.is_file():
            print(f"missing fixture: {path}", file=sys.stderr)
            return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    hashes = manifest.get("fixture_sha256", {})
    for name, expected in hashes.items():
        path = _FIXTURES / name
        actual = _sha(path)
        if actual != expected:
            print(f"hash mismatch for {name}: expected {expected}, got {actual}", file=sys.stderr)
            return 1
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    responses = snapshot.get("responses", {})
    if len(responses) < 20:
        print(f"snapshot too small: {len(responses)} responses", file=sys.stderr)
        return 1
    body = json.dumps(snapshot)
    if "change-me-admin" in body or "ATLAS_LLM_API_KEY" in body:
        print("snapshot contains forbidden credential material", file=sys.stderr)
        return 1
    print(f"showcase fixtures ok ({len(responses)} responses)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
