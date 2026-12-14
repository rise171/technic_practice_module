"""HTTP-роутеры для модуля Submissions"""
from fastapi import APIRouter, Depends, UploadFile, File, Form, Query, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, List

from app.core.database import get_db
from app.models.user import User
from app.schemas.submission import SubmissionResponse
from app.services.submission_service import SubmissionService
from app.api.deps import require_student, require_instructor, require_admin, get_arq_pool, require_student_or_instructor

router = APIRouter(prefix="/submissions", tags=["submissions"])


@router.post("/", response_model=SubmissionResponse)
async def create_submission(
    task_id: str = Form(...),
    language: str = Form(...),
    project_name: str = Form(...),
    main_file: str = Form(...),
    run_command: Optional[str] = Form(None),
    compile_command: Optional[str] = Form(None),
    dependencies: Optional[str] = Form(None),
    web_mode: bool = Form(False),
    archive: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_student),
    arq_pool = Depends(get_arq_pool)  # <-- ЯВНАЯ ПЕРЕДАЧА ПУЛА
):
    service = SubmissionService(db, arq_pool)  # <-- ПЕРЕДАЧА В СЕРВИС
    return await service.create_submission(
        task_id=task_id, language=language, project_name=project_name,
        main_file=main_file, run_command=run_command, compile_command=compile_command,
        dependencies=dependencies, web_mode=web_mode, archive=archive, user=current_user
    )

@router.get("/{submission_id}/logs")
async def get_submission_logs(
    submission_id: str,
    offset: int = Query(0, description="Смещение в байтах для получения новых логов"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_student)
):
    """Получение логов контейнера с поддержкой инкрементального обновления"""
    service = SubmissionService(db, None)  # Для чтения логов ARQ-пул не нужен
    return await service.get_logs(submission_id, offset)

@router.get("/{submission_id}", response_model=SubmissionResponse)
async def get_submission(
    submission_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_student)
):
    service = SubmissionService(db, None)  # Для чтения пул не нужен
    return await service.get_submission(submission_id, current_user)

@router.get("/{submission_id}/access")
async def get_submission_access(
    submission_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_student)
):
    """Получить ссылку для доступа к запущенному веб-приложению студента"""
    service = SubmissionService(db, None)
    return await service.get_access_link(submission_id, current_user)

@router.post("/{submission_id}/stop", dependencies=[Depends(require_admin)])
async def stop_specific_container(
    submission_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Принудительная остановка конкретного контейнера студента (только админ)"""
    service = SubmissionService(db, None)
    return await service.stop_container(submission_id)


@router.post("/admin/stop-all", dependencies=[Depends(require_admin)])
async def stop_all_student_containers(db: AsyncSession = Depends(get_db)):
    """Массовая остановка всех активных студенческих контейнеров (только админ)"""
    service = SubmissionService(db, None)
    return await service.stop_all_containers()

@router.get("/user/{user_id}", response_model=List[SubmissionResponse])
async def get_user_submissions(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_instructor)
):
    service = SubmissionService(db, None)
    return await service.get_user_submissions(user_id)

@router.post("/user/{user_id}/stop")
async def stop_user_containers(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_student_or_instructor)
):
    """
    Остановка всех запущенных контейнеров пользователя.

    Студент — только собственные контейнеры.
    Преподаватель — контейнеры любого студента.
    Администратор — контейнеры любого пользователя.
    """

    service = SubmissionService(db, None)

    return await service.stop_user_containers(
        user_id=user_id,
        current_user=current_user
    )

@router.get("/admin/all", response_model=List[SubmissionResponse])
async def get_all_submissions(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    """
    Получение полного списка отправок всех пользователей.
    Доступно только администратору.
    """

    service = SubmissionService(db, None)

    return await service.get_all_submissions()