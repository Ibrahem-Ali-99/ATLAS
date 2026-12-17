"""Every mapped table, for processes that do not load the API."""

# ruff: noqa: F401
from app.domains.agents import models as agents_models
from app.domains.approvals import models as approvals_models
from app.domains.assistant import models as assistant_models
from app.domains.assistant import public_budget as assistant_public_budget
from app.domains.audit import models as audit_models
from app.domains.automation import models as automation_models
from app.domains.billing import models as billing_models
from app.domains.campaigns import models as campaigns_models
from app.domains.crm import models as crm_models
from app.domains.identity import invitation_models as identity_invitation_models
from app.domains.identity import models as identity_models
from app.domains.inbox import models as inbox_models
from app.domains.industry import models as industry_models
from app.domains.integrations import calendar_models as integrations_calendar_models
from app.domains.integrations import domain_models as integrations_domain_models
from app.domains.integrations import models as integrations_models
from app.domains.intelligence import models as intelligence_models
from app.domains.knowledge import models as knowledge_models
from app.domains.knowledge import reindex_models as knowledge_reindex_models
from app.domains.ml import models as ml_models
from app.domains.observability import models as observability_models
from app.domains.onboarding import models as onboarding_models
from app.domains.platform import models as platform_models
