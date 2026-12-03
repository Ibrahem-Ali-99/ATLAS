"""Replay retained ATLAS 2.0 provider responses through current grounding."""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path

from app.domains.assistant.grounding import (
    EVIDENCE_FALLBACK_HEADER,
    EvidenceItem,
    EvidencePack,
    VerificationStatus,
    ground_response,
)


def replay(paths: list[Path]) -> dict[str, object]:
    total = changed = unsupported = unverified = 0
    rows: list[dict[str, object]] = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            items = tuple(EvidenceItem.model_validate(item) for item in record["evidence_pack"])
            organization_id = items[0].organization_id if items else uuid.uuid4()
            pack = EvidencePack(
                request_id=uuid.uuid4(), organization_id=organization_id, items=items
            )
            raw_answer = record.get("grounding_input", record["raw_answer"])
            grounded = ground_response(
                record["question"],
                raw_answer,
                pack,
                fallback=raw_answer.startswith(EVIDENCE_FALLBACK_HEADER),
            )
            prior = record.get("grounded") or {}
            total += 1
            changed += int(
                prior.get("final_response") != grounded.final_response
                or prior.get("status") != grounded.status
            )
            unsupported += sum(
                claim.verification is VerificationStatus.unsupported for claim in grounded.claims
            )
            unverified += sum(
                claim.verification is VerificationStatus.unverified for claim in grounded.claims
            )
            rows.append(
                {
                    "mode": record["mode"],
                    "question": record["question"],
                    "status": grounded.status,
                    "final_response": grounded.final_response,
                    "missing": list(grounded.missing_requirements),
                    "cited": list(grounded.citation_evidence_ids),
                }
            )
    return {
        "files": [str(path) for path in paths],
        "records": total,
        "changed_by_current_grounding": changed,
        "unsupported_claims": unsupported,
        "unverified_claims": unverified,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.paths), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
