import time

from sqlalchemy.orm import Session

from app.domains.platform.service import health, list_organizations, overview
from tests.factories import make_organization


def test_platform_directory_and_overview_are_locally_measurable(db: Session) -> None:
    for index in range(8):
        make_organization(db, f"Perf Org {index}", f"perf-org-{index}")
    samples: list[float] = []
    for _ in range(12):
        started = time.perf_counter()
        overview(db)
        list_organizations(db, query="perf", limit=20, offset=0)
        health(db)
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    p50 = samples[len(samples) // 2]
    p95 = samples[int(len(samples) * 0.95) - 1]
    assert p50 < 5_000
    assert p95 < 8_000
