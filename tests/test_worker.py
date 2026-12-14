import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime

from app.workers.tasks import check_code, stop_student_container
from app.models.enums import CodeStatus


# ============================================================
# Фикстуры для моков
# ============================================================

@pytest.fixture
def mock_db_session():
    """Мок для AsyncSessionLocal"""
    session = AsyncMock()
    # По умолчанию session.get возвращает None
    session.get.return_value = None

    # Мок для контекстного менеджера (async with AsyncSessionLocal())
    mock_ctx = MagicMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=session)
    mock_ctx.__aexit__ = AsyncMock(return_value=None)
    return mock_ctx, session


@pytest.fixture
def mock_podman_runner():
    """Мок для PodmanRunner"""
    with patch("app.workers.tasks.PodmanRunner.run_project", new_callable=AsyncMock) as mock_run, \
            patch("app.workers.tasks.PodmanRunner.stop_container", new_callable=AsyncMock) as mock_stop:
        yield mock_run, mock_stop


# ============================================================
# Тесты для check_code
# ============================================================

@pytest.mark.asyncio
async def test_check_code_submission_not_found(mock_db_session, mock_podman_runner):
    """Тест: отправка не найдена в БД"""
    mock_ctx, mock_session = mock_db_session
    mock_session.get.return_value = None  # Возвращаем None

    with patch("app.workers.tasks.AsyncSessionLocal", return_value=mock_ctx):
        result = await check_code({}, submission_id=999)

        assert result["status"] == "error"
        assert "not found" in result["message"]


@pytest.mark.asyncio
async def test_check_code_success(mock_db_session, mock_podman_runner):
    """Тест: успешное выполнение кода"""
    mock_ctx, mock_session = mock_db_session
    mock_run, _ = mock_podman_runner

    # Имитируем найденную отправку
    mock_sub = MagicMock()
    mock_sub.id = 1
    mock_sub.status = "pending"
    mock_session.get.return_value = mock_sub

    # Имитируем успешный ответ от Podman
    mock_run.return_value = {"status": "success", "execution_time_ms": 1500}

    with patch("app.workers.tasks.AsyncSessionLocal", return_value=mock_ctx):
        result = await check_code({}, submission_id=1)

        # Проверяем, что статус обновился на COMPLETED
        assert mock_sub.status == CodeStatus.COMPLETED
        assert mock_sub.execution_time_ms == 1500
        assert result["status"] == "success"
        # Проверяем, что коммит в БД был вызван
        assert mock_session.commit.call_count == 2  # Один после статуса "processing", второй после результата


@pytest.mark.asyncio
async def test_check_code_failed_execution(mock_db_session, mock_podman_runner):
    """Тест: Podman вернул ошибку"""
    mock_ctx, mock_session = mock_db_session
    mock_run, _ = mock_podman_runner

    mock_sub = MagicMock()
    mock_sub.id = 1
    mock_session.get.return_value = mock_sub

    # Имитируем ошибку от Podman
    mock_run.return_value = {"status": "failed", "stderr": "Compilation error"}

    with patch("app.workers.tasks.AsyncSessionLocal", return_value=mock_ctx):
        result = await check_code({}, submission_id=1)

        assert mock_sub.status == CodeStatus.FAILED
        assert mock_sub.error_message == "Compilation error"


@pytest.mark.asyncio
async def test_check_code_exception(mock_db_session, mock_podman_runner):
    """Тест: возникло исключение при запуске"""
    mock_ctx, mock_session = mock_db_session
    mock_run, _ = mock_podman_runner

    mock_sub = MagicMock()
    mock_session.get.return_value = mock_sub

    # Podman выбрасывает исключение
    mock_run.side_effect = Exception("Podman crashed")

    with patch("app.workers.tasks.AsyncSessionLocal", return_value=mock_ctx):
        result = await check_code({}, submission_id=1)

        assert result["status"] == "error"
        assert "Podman crashed" in result["message"]
        assert mock_sub.status == CodeStatus.FAILED


@pytest.mark.asyncio
async def test_check_code_web_mode_schedules_stop(mock_db_session, mock_podman_runner):
    """Тест: в режиме web_mode планируется остановка контейнера"""
    mock_ctx, mock_session = mock_db_session
    mock_run, _ = mock_podman_runner

    mock_sub = MagicMock()
    mock_sub.arq_job_id = "job-123"
    mock_session.get.return_value = mock_sub

    # Имитируем, что контейнер запущен (веб-режим)
    mock_run.return_value = {"status": "running"}

    # Мокаем создание пула Redis
    mock_redis = AsyncMock()
    mock_pool_ctx = MagicMock()
    mock_pool_ctx.__aenter__ = AsyncMock(return_value=mock_redis)
    mock_pool_ctx.__aexit__ = AsyncMock(return_value=None)

    with patch("app.workers.tasks.AsyncSessionLocal", return_value=mock_ctx), \
            patch("app.workers.tasks.create_pool", return_value=mock_pool_ctx):
        await check_code({}, submission_id=1, web_mode=True)

        assert mock_sub.status == CodeStatus.RUNNING
        # Проверяем, что в очередь ARQ добавлена задача на остановку
        mock_redis.enqueue_job.assert_called_once()
        args, kwargs = mock_redis.enqueue_job.call_args
        assert args[0] == "stop_student_container"
        assert args[1] == "job-123"


# ============================================================
# Тесты для stop_student_container
# ============================================================

@pytest.mark.asyncio
async def test_stop_student_container_success(mock_db_session, mock_podman_runner):
    """Тест: успешная остановка контейнера"""
    mock_ctx, mock_session = mock_db_session
    _, mock_stop = mock_podman_runner

    # Имитируем успешную остановку
    mock_stop.return_value = {"status": "stopped"}

    # Имитируем найденную отправку в статусе RUNNING
    mock_sub = MagicMock()
    mock_sub.id = 1
    mock_sub.status = CodeStatus.RUNNING

    # Мокаем результат execute для session.execute(select(...))
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_sub
    mock_session.execute.return_value = mock_result

    with patch("app.workers.tasks.AsyncSessionLocal", return_value=mock_ctx):
        result = await stop_student_container({}, "job-123")

        assert result["status"] == "stopped"
        assert mock_sub.status == CodeStatus.COMPLETED
        assert mock_session.commit.called


@pytest.mark.asyncio
async def test_stop_student_container_not_running(mock_db_session, mock_podman_runner):
    """Тест: контейнер уже остановлен или не найден"""
    mock_ctx, mock_session = mock_db_session
    _, mock_stop = mock_podman_runner

    mock_stop.return_value = {"status": "error"}

    # Отправка найдена, но она не в статусе RUNNING
    mock_sub = MagicMock()
    mock_sub.status = CodeStatus.COMPLETED

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_sub
    mock_session.execute.return_value = mock_result

    with patch("app.workers.tasks.AsyncSessionLocal", return_value=mock_ctx):
        await stop_student_container({}, "job-123")

        # Статус не должен измениться, коммит не вызывается
        assert mock_sub.status == CodeStatus.COMPLETED
        assert not mock_session.commit.called