"""Репозиторий для работы с задачами"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional, List

from app.models.task import Task
from app.models.enums import TaskStatus


class TaskRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, task_id: str) -> Optional[Task]:
        result = await self.db.execute(select(Task).where(Task.id == task_id))
        return result.scalar_one_or_none()

    async def get_all(
            self,
            status_filter: Optional[TaskStatus] = None,
            student_only: bool = False
    ) -> List[Task]:
        query = select(Task)

        if student_only:
            query = query.where(Task.status == TaskStatus.ACTIVE)
        elif status_filter:
            query = query.where(Task.status == status_filter)

        query = query.order_by(Task.created_at.desc())
        result = await self.db.execute(query)
        return result.scalars().all()

    async def create(self, task: Task) -> Task:
        self.db.add(task)
        await self.db.commit()
        await self.db.refresh(task)
        return task

    async def update(self, task: Task, **kwargs) -> Task:
        for field, value in kwargs.items():
            setattr(task, field, value)
        await self.db.commit()
        await self.db.refresh(task)
        return task

    async def delete(self, task: Task) -> None:
        await self.db.delete(task)
        await self.db.commit()