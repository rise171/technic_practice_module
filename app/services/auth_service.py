"""Бизнес-логика аутентификации и регистрации"""
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.user_repo import UserRepository
from app.core.security import get_password_hash, verify_password, create_access_token
from app.models.user import User
from app.schemas.auth import UserCreate, LoginRequest, TokenResponse


class AuthService:
    def __init__(self, db: AsyncSession):
        self.repo = UserRepository(db)

    async def register(self, data: UserCreate) -> User:
        # Проверка уникальности
        existing = await self.repo.get_by_username(data.username)
        if existing:
            raise HTTPException(status_code=400, detail="Username already exists")

        user = User(
            username=data.username,
            password_hash=get_password_hash(data.password),
            role=data.role
        )
        return await self.repo.create(user)

    async def login(self, credentials: LoginRequest) -> TokenResponse:
        user = await self.repo.get_by_username(credentials.username)

        if not user or not verify_password(credentials.password, user.password_hash):
            raise HTTPException(
                status_code=401,
                detail="Invalid credentials"
            )

        token = create_access_token(data={"sub": user.id, "role": user.role.value})
        return TokenResponse(access_token=token, role=user.role)