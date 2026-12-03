import time

from sqlalchemy.orm import Session

from app.domains.identity.models import MembershipRole
from app.domains.industry.catalog import get_pack
from app.domains.industry.service import apply_pack, dashboard_metrics, preview_pack
from tests.factories import make_membership, make_organization, make_user


def test_pack_preview_apply_and_dashboard_are_locally_measurable(db: Session) -> None:
    user = make_user(db, "industry-perf@example.com")
    organization = make_organization(db, "Perf Services", "perf-services")
    make_membership(db, user, organization, MembershipRole.admin)
    samples: list[float] = []
    for _ in range(12):
        started = time.perf_counter()
        preview_pack(db, organization.id, "professional-services")
        dashboard_metrics(db, organization.id)
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    p50 = samples[len(samples) // 2]
    p95 = samples[int(len(samples) * 0.95) - 1]
    apply_started = time.perf_counter()
    apply_pack(db, organization.id, "general-business", user.id)
    apply_ms = (time.perf_counter() - apply_started) * 1000
    assert get_pack("professional-services").id == "professional-services"
    assert get_pack("real-estate").id == "real-estate"
    assert get_pack("digital-agency").id == "digital-agency"
    assert p50 < 5_000
    assert p95 < 8_000
    assert apply_ms < 8_000
    print(
        f"industry_preview_dashboard n=12 p50_ms={p50:.1f} p95_ms={p95:.1f} apply_ms={apply_ms:.1f}"
    )
