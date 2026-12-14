"""Бизнес-логика управления задачами"""
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, List
import uuid

from app.api.deps import validate_uuid
from app.repositories.task_repo import TaskRepository
from app.models.task import Task
from app.models.user import User
from app.models.enums import UserRole, TaskStatus
from app.schemas.task import TaskCreate, TaskUpdate



class TaskService:
    def __init__(self, db: AsyncSession):
        self.repo = TaskRepository(db)

    async def create_task(self, data: TaskCreate, author: User) -> Task:
        task = Task(
            title=data.title,
            subject=data.subject,
            description=data.description,
            deadline=data.deadline,
            priority=data.priority,
            status=data.status,
            author_id=author.id,
        )
        return await self.repo.create(task)

    async def list_tasks(
            self,
            current_user: User,
            status_filter: Optional[TaskStatus] = None
    ) -> List[Task]:
        student_only = current_user.role == UserRole.STUDENT
        return await self.repo.get_all(status_filter=status_filter, student_only=student_only)

    async def get_task(self, task_id: str, current_user: User) -> Task:
        validate_uuid(task_id, "task_id")
        task = await self.repo.get_by_id(task_id)

        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

        # Бизнес-правило: студенты не видят черновики
        if current_user.role == UserRole.STUDENT and task.status == TaskStatus.DRAFT:
            raise HTTPException(status_code=403, detail="Access denied")

        return task

    async def update_task(
            self,
            task_id: str,
            data: TaskUpdate,
            current_user: User
    ) -> Task:
        validate_uuid(task_id, "task_id")
        task = await self.repo.get_by_id(task_id)

        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

        # Бизнес-правило: редактировать может только автор или админ
        if task.author_id != current_user.id and current_user.role != UserRole.ADMIN:
            raise HTTPException(status_code=403, detail="Only author or admin can edit this task")

        update_data = data.model_dump(exclude_unset=True)
        return await self.repo.update(task, **update_data)

    async def delete_task(self, task_id: str, current_user: User) -> None:
        validate_uuid(task_id, "task_id")
        task = await self.repo.get_by_id(task_id)

        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

        if task.author_id != current_user.id and current_user.role != UserRole.ADMIN:
            raise HTTPException(status_code=403, detail="Only author or admin can delete this task")

        await self.repo.delete(task)