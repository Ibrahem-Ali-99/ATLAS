from datetime import timedelta
from urllib.parse import urlencode
from uuid import uuid4

import structlog
from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.responses import Response

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import attach_session_cookie, clear_session_cookie, hash_password
from app.domains.demo.access import is_visitor_email, is_visitor_slug
from app.domains.identity.dependencies import CsrfSession, CurrentSession, CurrentUser, DbSession
from app.domains.identity.login_limit import (
    flow_is_limited,
    login_is_limited,
    note_flow_attempt,
    note_login_failure,
    note_login_success,
)
from app.domains.identity.models import User, UserSession
from app.domains.identity.schemas import (
    AuthResponse,
    EmailVerificationRequest,
    EmailVerificationResponse,
    LoginRequest,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    RegistrationRequest,
    RegistrationResponse,
    membership_out,
    user_out,
)
from app.domains.identity.service import (
    authenticate,
    change_password,
    create_email_verification_token,
    create_password_reset,
    list_memberships,
    normalize_email,
    reset_password,
    revoke_session,
    start_session,
    verify_email,
)
from app.integrations.email import OutboundEmail, send_email

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/auth")


def _auth_response(db: DbSession, user: User, session: UserSession) -> AuthResponse:
    from app.domains.platform.service import is_platform_operator

    memberships = [
        membership_out(organization, membership.role, membership.id)
        for organization, membership in list_memberships(db, user.id)
    ]
    demo = any(is_visitor_slug(item.organization_slug) for item in memberships)
    return AuthResponse(
        user=user_out(user),
        memberships=memberships,
        csrf_token=session.csrf_token,
        demo=demo,
        demo_expires_at=session.expires_at if demo else None,
        onboarding_required=not bool(memberships),
        platform_operator=is_platform_operator(db, user),
    )


def _public_email_link(path: str, token: str) -> str:
    origins = get_settings().cors_origin_list
    origin = origins[0] if origins else "http://127.0.0.1:3000"
    return f"{origin.rstrip('/')}/{path}#token={token}"


@router.post("/register", response_model=RegistrationResponse, status_code=202)
def register(body: RegistrationRequest, request: Request, db: DbSession) -> RegistrationResponse:
    settings = get_settings()
    if not settings.self_service_registration_enabled:
        raise AppError(404, "registration_disabled", "Self-service registration is not enabled")
    email = normalize_email(str(body.email))
    client_key = request.client.host if request.client is not None else "unknown"
    if flow_is_limited(db, "registration", client_key, email):
        raise AppError(429, "rate_limited", "Too many registration attempts. Wait and try again.")
    note_flow_attempt(db, "registration", client_key, email)
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user is None:
        user = User(
            email=email,
            full_name=body.full_name.strip(),
            password_hash=hash_password(body.password),
            is_active=True,
            email_verified_at=None,
        )
        db.add(user)
        try:
            db.commit()
            db.refresh(user)
        except IntegrityError:
            db.rollback()
            user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user is not None and user.is_active and user.email_verified_at is None:
        token = create_email_verification_token(db, user)
        try:
            send_email(
                OutboundEmail(
                    recipient=email,
                    subject="Verify your ATLAS account",
                    body=(
                        "Verify your ATLAS account within 24 hours:\n\n"
                        + _public_email_link("verify-email", token)
                    ),
                    idempotency_key=uuid4().hex,
                )
            )
        except Exception:
            logger.warning("email_verification_delivery_failed", error_code="delivery_failed")
    return RegistrationResponse(
        detail="If registration is available, a verification message will be sent.",
    )


@router.post("/resend-verification", response_model=RegistrationResponse, status_code=202)
def resend_verification(
    body: PasswordResetRequest, request: Request, db: DbSession
) -> RegistrationResponse:
    email = normalize_email(str(body.email))
    client_key = request.client.host if request.client is not None else "unknown"
    if flow_is_limited(db, "verification", client_key, email):
        raise AppError(429, "rate_limited", "Too many verification requests. Wait and try again.")
    note_flow_attempt(db, "verification", client_key, email)
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user is not None and user.is_active and user.email_verified_at is None:
        token = create_email_verification_token(db, user)
        try:
            send_email(
                OutboundEmail(
                    recipient=email,
                    subject="Verify your ATLAS account",
                    body=(
                        "Verify your ATLAS account within 24 hours:\n\n"
                        + _public_email_link("verify-email", token)
                    ),
                    idempotency_key=uuid4().hex,
                )
            )
        except Exception:
            logger.warning("email_verification_delivery_failed", error_code="delivery_failed")
    return RegistrationResponse(
        detail="If the account exists, a verification message will be sent."
    )


@router.post("/verify-email", response_model=EmailVerificationResponse)
def confirm_email(body: EmailVerificationRequest, db: DbSession) -> EmailVerificationResponse:
    verify_email(db, body.token)
    return EmailVerificationResponse(detail="Email address verified. You can now sign in.")


@router.post("/login", response_model=AuthResponse)
def login(body: LoginRequest, request: Request, response: Response, db: DbSession) -> AuthResponse:
    email = normalize_email(body.email)
    client_key = request.client.host if request.client is not None else "unknown"
    if login_is_limited(db, client_key, email):
        logger.info("login_rate_limited")
        raise AppError(429, "rate_limited", "Too many login attempts. Wait and try again.")
    if is_visitor_email(email):
        note_login_failure(db, client_key, email)
        logger.info("login_failed")
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    user = authenticate(db, body.email, body.password)
    if user is None:
        note_login_failure(db, client_key, email)
        logger.info("login_failed")
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    if user.email_verified_at is None:
        raise AppError(
            403, "email_verification_required", "Verify your email address before signing in"
        )
    note_login_success(db, email)
    settings = get_settings()
    record = start_session(db, user, timedelta(hours=settings.session_ttl_hours))
    attach_session_cookie(response, settings, record.id)
    logger.info("login_succeeded", user_id=str(user.id))
    return _auth_response(db, user, record)


@router.post("/logout", status_code=204)
def logout(db: DbSession, session: CsrfSession) -> Response:
    revoke_session(db, session)
    response = Response(status_code=204)
    clear_session_cookie(response, get_settings())
    logger.info("logout", user_id=str(session.user_id))
    return response


@router.get("/me", response_model=AuthResponse)
def me(db: DbSession, user: CurrentUser, session: CurrentSession) -> AuthResponse:
    return _auth_response(db, user, session)


@router.post("/password", status_code=204)
def update_password(body: PasswordChange, db: DbSession, session: CsrfSession) -> Response:
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise AppError(401, "unauthenticated", "Sign in to continue")
    change_password(db, user, session.id, body.current_password, body.new_password)
    logger.info("password_changed", user_id=str(user.id))
    return Response(status_code=204)


@router.post("/forgot-password", status_code=202)
def forgot_password(body: PasswordResetRequest, request: Request, db: DbSession) -> dict[str, str]:
    email = normalize_email(str(body.email))
    client_key = request.client.host if request.client is not None else "unknown"
    if flow_is_limited(db, "password-reset", client_key, email):
        raise AppError(
            429,
            "rate_limited",
            "Too many password recovery requests. Wait and try again.",
        )
    note_flow_attempt(db, "password-reset", client_key, email)
    allowed_origins = get_settings().cors_origin_list
    visitor = is_visitor_email(email)
    token = None if visitor or not allowed_origins else create_password_reset(db, email)
    if token:
        web_url = allowed_origins[0]
        link = f"{web_url.rstrip('/')}/reset-password#{urlencode({'token': token})}"
        try:
            send_email(
                OutboundEmail(
                    recipient=email,
                    subject="Reset your ATLAS password",
                    body=f"Use this link within one hour to reset your ATLAS password:\n\n{link}",
                    idempotency_key=uuid4().hex,
                )
            )
        except Exception:
            logger.warning("password_reset_delivery_failed", error_code="delivery_failed")
    return {"detail": "If the account exists, reset instructions have been sent."}


@router.post("/reset-password", status_code=204)
def confirm_password_reset(body: PasswordResetConfirm, db: DbSession) -> Response:
    reset_password(db, body.token, body.password)
    return Response(status_code=204)
