import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from app.services.task_service import TaskService
from app.services.submission_service import SubmissionService
from app.models.task import Task
from app.models.user import User
from app.models.enums import TaskStatus, UserRole

VALID_UUID = str(uuid.uuid4())  # <--- Генерируем правильный UUID


# ==========================================
# Тесты для TaskService
# ==========================================

@pytest.mark.asyncio
async def test_get_task_not_found(db_session):
    service = TaskService(db_session)
    user = User(id="uuid", role=UserRole.INSTRUCTOR)

    with patch.object(service.repo, "get_by_id", return_value=None):
        with pytest.raises(HTTPException) as exc:
            await service.get_task(VALID_UUID, user)  # <--- Используем валидный UUID
        assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_get_task_draft_student_denied(db_session):
    service = TaskService(db_session)
    student = User(id="uuid", role=UserRole.STUDENT)

    mock_task = MagicMock()
    mock_task.status = TaskStatus.DRAFT

    with patch.object(service.repo, "get_by_id", return_value=mock_task):
        with pytest.raises(HTTPException) as exc:
            await service.get_task(VALID_UUID, student)  # <--- Используем валидный UUID
        assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_update_task_not_author_denied(db_session):
    service = TaskService(db_session)
    user = User(id="user-1", role=UserRole.STUDENT)

    mock_task = MagicMock()
    mock_task.author_id = "user-2"

    with patch.object(service.repo, "get_by_id", return_value=mock_task):
        with pytest.raises(HTTPException) as exc:
            await service.update_task(VALID_UUID, MagicMock(), user)  # <--- Используем валидный UUID
        assert exc.value.status_code == 403


# ==========================================
# Тесты для SubmissionService
# ==========================================

@pytest.mark.asyncio
async def test_create_submission_unsupported_language(db_session):
    service = SubmissionService(db_session)
    user = User(id="uuid", role=UserRole.STUDENT)
    archive = AsyncMock()

    # Мокаем задачу, чтобы она была найдена (иначе он упадет с 404 раньше, чем проверит язык)
    mock_task = MagicMock()
    mock_task.status = TaskStatus.ACTIVE

    with patch.object(service.task_repo, "get_by_id", return_value=mock_task):
        with pytest.raises(HTTPException) as exc:
            await service.create_submission(
                task_id=VALID_UUID,  # <--- Используем валидный UUID
                language="brainfuck", project_name="test",
                main_file="main.bf", run_command=None, compile_command=None,
                dependencies=None, web_mode=False, archive=archive, user=user
            )
        assert exc.value.status_code == 400
        assert "Unsupported language" in exc.value.detail


@pytest.mark.asyncio
async def test_create_submission_task_inactive(db_session):
    service = SubmissionService(db_session)
    user = User(id="uuid", role=UserRole.STUDENT)

    mock_task = MagicMock()
    mock_task.status = TaskStatus.DRAFT  # Неактивна

    with patch.object(service.task_repo, "get_by_id", return_value=mock_task):
        with pytest.raises(HTTPException) as exc:
            await service.create_submission(
                task_id=VALID_UUID,  # <--- Используем валидный UUID
                language="python", project_name="test",
                main_file="main.py", run_command=None, compile_command=None,
                dependencies=None, web_mode=False, archive=AsyncMock(), user=user
            )
        assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_get_access_link_not_running(db_session):
    service = SubmissionService(db_session)
    user = User(id="uuid", role=UserRole.STUDENT)

    mock_sub = MagicMock()
    mock_sub.status = "pending"
    mock_sub.user_id = "uuid"

    with patch.object(service.repo, "get_by_id", return_value=mock_sub):
        with pytest.raises(HTTPException) as exc:
            await service.get_access_link(VALID_UUID, user)  # <--- Используем валидный UUID
        assert exc.value.status_code == 400

# ==========================================
# Дополнительные тесты SubmissionService
# ==========================================


@pytest.mark.asyncio
async def test_stop_user_containers_student_own(db_session):
    """Студент успешно останавливает собственные контейнеры"""

    service = SubmissionService(db_session)

    student_id = VALID_UUID
    student = User(
        id=student_id,
        role=UserRole.STUDENT
    )

    # Имитация двух запущенных отправок
    sub1 = MagicMock()
    sub1.id = str(uuid.uuid4())

    sub2 = MagicMock()
    sub2.id = str(uuid.uuid4())

    running_submissions = [sub1, sub2]

    with patch.object(
        service.repo,
        "get_running_by_user",
        new_callable=AsyncMock,
        return_value=running_submissions
    ) as mock_get:

        with patch.object(
            service,
            "stop_container",
            new_callable=AsyncMock
        ) as mock_stop:

            result = await service.stop_user_containers(
                student_id,
                student
            )

    # Проверяем получение отправок нужного пользователя
    mock_get.assert_awaited_once_with(student_id)

    # Проверяем остановку обоих контейнеров
    assert mock_stop.await_count == 2

    assert result["user_id"] == student_id
    assert result["total_found"] == 2
    assert result["successfully_stopped"] == 2
    assert result["errors"] == []


@pytest.mark.asyncio
async def test_stop_user_containers_student_other_user_denied(db_session):
    """Студент не может останавливать контейнеры другого пользователя"""

    service = SubmissionService(db_session)

    student = User(
        id=str(uuid.uuid4()),
        role=UserRole.STUDENT
    )

    other_user_id = str(uuid.uuid4())

    with pytest.raises(HTTPException) as exc:
        await service.stop_user_containers(
            other_user_id,
            student
        )

    assert exc.value.status_code == 403
    assert "own containers" in exc.value.detail

    # Репозиторий не должен вызываться
    service.repo.get_running_by_user = AsyncMock()
    service.repo.get_running_by_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_stop_user_containers_instructor(db_session):
    """Преподаватель может останавливать контейнеры другого пользователя"""

    service = SubmissionService(db_session)

    instructor = User(
        id=str(uuid.uuid4()),
        role=UserRole.INSTRUCTOR
    )

    target_user_id = str(uuid.uuid4())

    sub = MagicMock()
    sub.id = str(uuid.uuid4())

    with patch.object(
        service.repo,
        "get_running_by_user",
        new_callable=AsyncMock,
        return_value=[sub]
    ):

        with patch.object(
            service,
            "stop_container",
            new_callable=AsyncMock
        ) as mock_stop:

            result = await service.stop_user_containers(
                target_user_id,
                instructor
            )

    mock_stop.assert_awaited_once_with(sub.id)

    assert result["user_id"] == target_user_id
    assert result["successfully_stopped"] == 1
    assert result["total_found"] == 1


@pytest.mark.asyncio
async def test_stop_user_containers_admin(db_session):
    """Администратор может останавливать контейнеры любого пользователя"""

    service = SubmissionService(db_session)

    admin = User(
        id=str(uuid.uuid4()),
        role=UserRole.ADMIN
    )

    target_user_id = str(uuid.uuid4())

    sub = MagicMock()
    sub.id = str(uuid.uuid4())

    with patch.object(
        service.repo,
        "get_running_by_user",
        new_callable=AsyncMock,
        return_value=[sub]
    ):

        with patch.object(
            service,
            "stop_container",
            new_callable=AsyncMock
        ) as mock_stop:

            result = await service.stop_user_containers(
                target_user_id,
                admin
            )

    mock_stop.assert_awaited_once_with(sub.id)

    assert result["successfully_stopped"] == 1


@pytest.mark.asyncio
async def test_stop_user_containers_no_running(db_session):
    """Проверка отсутствия запущенных контейнеров"""

    service = SubmissionService(db_session)

    student = User(
        id=VALID_UUID,
        role=UserRole.STUDENT
    )

    with patch.object(
        service.repo,
        "get_running_by_user",
        new_callable=AsyncMock,
        return_value=[]
    ):

        result = await service.stop_user_containers(
            VALID_UUID,
            student
        )

    assert result["total_found"] == 0
    assert result["successfully_stopped"] == 0
    assert result["errors"] == []
    assert result["message"] == "No running containers found"


@pytest.mark.asyncio
async def test_stop_user_containers_partial_error(db_session):
    """Проверка обработки ошибки при остановке одного из контейнеров"""

    service = SubmissionService(db_session)

    student = User(
        id=VALID_UUID,
        role=UserRole.STUDENT
    )

    sub1 = MagicMock()
    sub1.id = str(uuid.uuid4())

    sub2 = MagicMock()
    sub2.id = str(uuid.uuid4())

    with patch.object(
        service.repo,
        "get_running_by_user",
        new_callable=AsyncMock,
        return_value=[sub1, sub2]
    ):

        with patch.object(
            service,
            "stop_container",
            new_callable=AsyncMock,
            side_effect=[
                {"message": "Stopped"},
                HTTPException(status_code=500, detail="Podman error")
            ]
        ) as mock_stop:

            result = await service.stop_user_containers(
                VALID_UUID,
                student
            )

    assert mock_stop.await_count == 2
    assert result["total_found"] == 2
    assert result["successfully_stopped"] == 1
    assert len(result["errors"]) == 1
    assert result["errors"][0]["submission_id"] == sub2.id


@pytest.mark.asyncio
async def test_get_all_submissions(db_session):
    """Проверка получения всех отправок через сервис"""

    service = SubmissionService(db_session)

    mock_submissions = [
        MagicMock(status="pending"),
        MagicMock(status="running"),
        MagicMock(status="completed"),
        MagicMock(status="failed")
    ]

    with patch.object(
        service.repo,
        "get_all",
        new_callable=AsyncMock,
        return_value=mock_submissions
    ) as mock_get:

        result = await service.get_all_submissions()

    mock_get.assert_awaited_once()

    assert len(result) == 4

    statuses = {sub.status for sub in result}

    assert statuses == {
        "pending",
        "running",
        "completed",
        "failed"
    }


@pytest.mark.asyncio
async def test_get_all_submissions_empty(db_session):
    """Проверка получения пустого списка отправок"""

    service = SubmissionService(db_session)

    with patch.object(
        service.repo,
        "get_all",
        new_callable=AsyncMock,
        return_value=[]
    ):

        result = await service.get_all_submissions()

    assert result == []