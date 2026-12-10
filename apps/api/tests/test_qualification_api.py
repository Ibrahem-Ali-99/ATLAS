from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


def test_qualification_startup_skips_recovery_and_workers(monkeypatch):
    from app.domains.agents import service as agents
    from app.domains.automation import intents, worker, workflows
    from app.domains.knowledge import service as knowledge
    from app.domains.knowledge import worker as knowledge_worker

    calls = []

    def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("Qualification startup attempted background processing")

    monkeypatch.setattr(get_settings(), "qualification_api", True)
    monkeypatch.setenv("ATLAS_E2E_PROVIDER_TRANSPORT", "1")
    for module, name in (
        (knowledge, "resume_incomplete_documents"),
        (agents, "recover_runs"),
        (agents, "prepare_checkpoints"),
        (intents, "recover_intents"),
        (workflows, "recover_workflows"),
        (worker, "start"),
        (knowledge_worker, "start"),
    ):
        monkeypatch.setattr(module, name, forbidden)
    with TestClient(create_app()) as client:
        assert client.get("/").json() == {"service": "atlas-api"}
    assert not calls
