from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.domains.identity.models import MembershipRole, Organization, User


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class RegistrationRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    terms_acknowledged: Literal[True]


class RegistrationResponse(BaseModel):
    detail: str
    verification_required: bool = True


class EmailVerificationRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class EmailVerificationResponse(BaseModel):
    detail: str
    email_verified: bool = True


class OrganizationCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    industry: str = Field(min_length=2, max_length=120)
    team_size_range: Literal["1-5", "6-20", "21-50", "51-200", "201+"]
    timezone: str = Field(default="UTC", max_length=80)
    locale: str = Field(default="en-US", pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$")
    default_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    business_description: str | None = Field(default=None, max_length=1000)
    goals: list[
        Literal[
            "customers_sales",
            "customer_support",
            "repetitive_operations",
            "business_knowledge",
            "operational_issues",
            "business_performance",
        ]
    ] = Field(min_length=1, max_length=6)
    industry_pack_id: Literal[
        "general-business", "professional-services", "real-estate", "digital-agency"
    ] = "general-business"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    email_verified: bool


class MembershipOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: MembershipRole
    organization_lifecycle_status: str = "active"


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: MembershipRole
    lifecycle_status: str = "active"


class OrganizationCreateResponse(BaseModel):
    organization: OrganizationOut
    membership: MembershipOut
    onboarding: dict[str, object]


class OrganizationListResponse(BaseModel):
    organizations: list[OrganizationOut]


class AuthResponse(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    csrf_token: str
    demo: bool = False
    demo_expires_at: datetime | None = None
    onboarding_required: bool = False
    platform_operator: bool = False


class OrganizationAccessResponse(BaseModel):
    organization_id: uuid.UUID
    role: MembershipRole
    access: Literal["member", "admin"]


class OrganizationUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class TeamMemberOut(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: EmailStr
    full_name: str
    role: MembershipRole
    joined_at: datetime
    is_active: bool


class RoleUpdate(BaseModel):
    role: MembershipRole


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class InvitationCreate(BaseModel):
    email: EmailStr


class InvitationCreated(BaseModel):
    id: uuid.UUID
    email: EmailStr
    role: Literal["staff"]
    expires_at: datetime
    token: str | None = None


class InvitationStatusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    role: Literal["staff"]
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None = None
    created_at: datetime


class InvitationAccept(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: Literal["atlas-api"]


class ReadyResponse(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


def membership_out(
    organization: Organization, role: MembershipRole, membership_id: uuid.UUID
) -> MembershipOut:
    return MembershipOut(
        id=membership_id,
        organization_id=organization.id,
        organization_name=organization.name,
        organization_slug=organization.slug,
        role=role,
        organization_lifecycle_status=organization.lifecycle_status,
    )


def organization_out(organization: Organization, role: MembershipRole) -> OrganizationOut:
    return OrganizationOut(
        id=organization.id,
        name=organization.name,
        slug=organization.slug,
        role=role,
        lifecycle_status=organization.lifecycle_status,
    )


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        email_verified=user.email_verified_at is not None,
    )
