"""Зависимости FastAPI (Dependency Injection)"""
from typing import AsyncGenerator, Optional
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.core.database import get_db
from app.core.security import decode_access_token
from app.repositories.user_repo import UserRepository
from app.models.user import User
from app.models.enums import UserRole

security_scheme = HTTPBearer(auto_error=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async for session in get_db():
        yield session


def validate_uuid(value: str, field_name: str = "ID") -> str:
    try:
        uuid.UUID(str(value))
        return value
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Некорректный формат {field_name}: '{value}'. Ожидается UUID v4"
        )


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: AsyncSession = Depends(get_db_session)
) -> User:
    if not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})

    payload = decode_access_token(credentials.credentials)
    if payload is None or payload.get("sub") is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})

    repo = UserRepository(db)
    user = await repo.get_by_id(payload.get("sub"))

    if user is None:
        raise HTTPException(status_code=401, detail="User not found")

    return user


def require_role(*roles: UserRole):
    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in roles:
            allowed = ", ".join(r.value for r in roles)
            raise HTTPException(status_code=403, detail=f"Insufficient permissions. Required: {allowed}")
        return current_user
    return role_checker

require_student = require_role(UserRole.STUDENT)
require_instructor = require_role(UserRole.INSTRUCTOR, UserRole.ADMIN)
require_admin = require_role(UserRole.ADMIN)
require_student_or_instructor = require_role(
    UserRole.STUDENT,
    UserRole.INSTRUCTOR,
    UserRole.ADMIN
)

async def get_arq_pool(request: Request):
    """Получение пула ARQ из состояния приложения"""
    pool = getattr(request.app.state, 'arq_pool', None)
    if pool is None:
        raise HTTPException(status_code=503, detail="ARQ worker is not initialized")
    return pool