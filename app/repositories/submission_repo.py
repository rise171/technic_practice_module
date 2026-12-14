"""Репозиторий для работы с отправками (Submissions)"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from typing import Optional, List, Dict, Any

from app.models.submission import Submission


class SubmissionRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, submission_id: str) -> Optional[Submission]:
        """Получение отправки по ID"""
        result = await self.db.execute(
            select(Submission).where(Submission.id == submission_id)
        )
        return result.scalar_one_or_none()

    async def create(self, data: Dict[str, Any]) -> Submission:
        """Создание новой отправки"""
        submission = Submission(**data)
        self.db.add(submission)
        await self.db.commit()
        await self.db.refresh(submission)
        return submission

    async def update(self, submission: Submission, **kwargs) -> Submission:
        """Обновление полей отправки"""
        for field, value in kwargs.items():
            setattr(submission, field, value)
        await self.db.commit()
        await self.db.refresh(submission)
        return submission

    async def get_by_user(self, user_id: str) -> List[Submission]:
        """Все отправки конкретного пользователя"""
        result = await self.db.execute(
            select(Submission)
            .where(Submission.user_id == user_id)
            .order_by(Submission.created_at.desc())
        )
        return result.scalars().all()

    async def get_by_task(self, task_id: str) -> List[Submission]:
        """Все отправки по конкретной задаче"""
        result = await self.db.execute(
            select(Submission)
            .where(Submission.task_id == task_id)
            .order_by(Submission.created_at.desc())
        )
        return result.scalars().all()

    async def get_running_submissions(self) -> List[Submission]:
        """Получить все отправки со статусом 'running' (для массовой остановки)"""
        result = await self.db.execute(
            select(Submission).where(Submission.status == "running")
        )
        return result.scalars().all()

    async def get_running_by_user(self, user_id: str) -> List[Submission]:
        """Получение всех запущенных отправок конкретного пользователя"""
        result = await self.db.execute(
            select(Submission)
            .where(
                Submission.user_id == user_id,
                Submission.status == "running"
            )
            .order_by(Submission.created_at.desc())
        )
        return result.scalars().all()

    async def get_all(self) -> List[Submission]:
        """Получение всех отправок независимо от статуса"""
        result = await self.db.execute(
            select(Submission)
            .order_by(Submission.created_at.desc())
        )
        return result.scalars().all()

    async def count_by_user(self, user_id: str) -> int:
        """Подсчет количества отправок пользователя (для пагинации)"""
        result = await self.db.execute(
            select(func.count()).where(Submission.user_id == user_id)
        )
        return result.scalar() or 0