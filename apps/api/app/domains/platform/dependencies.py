from typing import Annotated

from fastapi import Depends

from app.core.errors import AppError
from app.domains.identity.dependencies import CsrfSession, CurrentUser, DbSession
from app.domains.identity.models import User
from app.domains.platform.service import is_platform_operator


def require_platform_operator(user: CurrentUser, db: DbSession) -> User:
    if not is_platform_operator(db, user):
        raise AppError(403, "forbidden", "Platform operator authorization is required")
    return user


PlatformOperatorUser = Annotated[User, Depends(require_platform_operator)]


def require_platform_operator_csrf(_csrf: CsrfSession, operator: PlatformOperatorUser) -> User:
    return operator


CsrfPlatformOperator = Annotated[User, Depends(require_platform_operator_csrf)]
