"""HTTP-роутеры для модуля задач"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, List

from app.core.database import get_db
from app.models.user import User
from app.models.enums import TaskStatus
from app.schemas.task import TaskCreate, TaskUpdate, TaskResponse
from app.services.task_service import TaskService
from app.api.deps import get_current_user, require_instructor

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("/", response_model=TaskResponse, status_code=201)
async def create_task(
    data: TaskCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_instructor)
):
    """Создание нового задания (только преподаватель/админ)"""
    service = TaskService(db)
    return await service.create_task(data, current_user)


@router.get("/", response_model=List[TaskResponse])
async def list_tasks(
    status_filter: Optional[TaskStatus] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Список заданий. Студенты видят только активные."""
    service = TaskService(db)
    return await service.list_tasks(current_user, status_filter)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Получение задания по ID"""
    service = TaskService(db)
    return await service.get_task(task_id, current_user)


@router.put("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: str,
    data: TaskUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_instructor)
):
    """Обновление задания (только автор или админ)"""
    service = TaskService(db)
    return await service.update_task(task_id, data, current_user)


@router.delete("/{task_id}", status_code=204)
async def delete_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_instructor)
):
    """Удаление задания (только автор или админ)"""
    service = TaskService(db)
    await service.delete_task(task_id, current_user)