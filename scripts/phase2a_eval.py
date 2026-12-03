"""Generate Phase 2A deterministic results and an immutable local manifest.

Usage from the repository root:
    python scripts/phase2a_eval.py --out var/phase2a
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.domains.evaluation.phase2a import (
    build_fixture_workspace,
    run_deterministic_baseline,
)
from app.domains.evaluation.phase2a.hashing import canonical_json
from app.domains.evaluation.phase2a.runner import (
    fixture_manifest_sha256,
    manifest_payload,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "var" / "phase2a")
    args = parser.parse_args()
    workspace = build_fixture_workspace()
    report = run_deterministic_baseline(workspace)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "fixture-manifest.json").write_text(
        canonical_json(manifest_payload(workspace)) + "\n", encoding="utf-8"
    )
    (args.out / "deterministic-local-baseline.json").write_text(
        json.dumps(asdict(report), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    seal = {
        "corpus_version": workspace.corpus_version,
        "seed": workspace.seed,
        "fixture_manifest_sha256": fixture_manifest_sha256(workspace),
        "case_counts": {
            split: sum(case.split == split for case in workspace.cases)
            for split in ("development", "validation", "sealed", "adversarial")
        },
    }
    (args.out / "sealed-acceptance-manifest.json").write_text(
        json.dumps(seal, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(seal, indent=2, sort_keys=True))
    print(json.dumps({"aggregates": report.aggregates}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
