
"""Общие фикстуры для всех тестов."""

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from httpx import ASGITransport, AsyncClient
from sqlalchemy import StaticPool
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker


# ============================================================
# 1. Пути и переменные окружения
# ============================================================

ROOT_DIR = Path(__file__).resolve().parent.parent

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Загружаем .env ДО импорта приложения и его настроек.
ENV_FILE = ROOT_DIR / ".env"
load_dotenv(dotenv_path=ENV_FILE, override=True)


# ============================================================
# 2. Импорт приложения
# ============================================================

from app.main import app
from app.core.database import Base, get_db
from app.models import TaskPriority


# ============================================================
# 3. Настройки тестов
# ============================================================

# Временная SQLite-база для запросов тестового клиента.
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

ARCHIVES_DIR = Path(__file__).resolve().parent / "fixtures" / "archives"


# ============================================================
# 4. ARQ worker для интеграционных тестов
# ============================================================

@pytest.fixture(scope="session")
def arq_worker():
    """
    Запускает настоящий ARQ worker для интеграционных тестов.

    Подключается к Redis через localhost и использует пароль из .env.
    """

    import redis

    from app.core.config import settings

    redis_host = str(settings.REDIS_HOST)
    redis_port = int(settings.REDIS_PORT)
    redis_password = settings.REDIS_PASSWORD or None

    # Проверяем подключение к Redis.
    redis_client = redis.Redis(
        host=redis_host,
        port=redis_port,
        password=redis_password,
        db=0,
        socket_connect_timeout=5,
        socket_timeout=5,
        decode_responses=True,
    )

    try:
        redis_client.ping()
    except redis.exceptions.RedisError as exc:
        pytest.fail(
            f"Не удалось подключиться к Redis "
            f"({redis_host}:{redis_port}): {exc}",
            pytrace=False,
        )

    # Проверяем наличие Podman.
    podman_path = shutil.which("podman")

    if podman_path is None:
        pytest.fail(
            "Podman не найден. Он необходим для интеграционных тестов.",
            pytrace=False,
        )

    # Передаём настройки Redis дочернему процессу ARQ.
    worker_env = os.environ.copy()
    worker_env["REDIS_HOST"] = redis_host
    worker_env["REDIS_PORT"] = str(redis_port)

    if redis_password:
        worker_env["REDIS_PASSWORD"] = str(redis_password)
    else:
        worker_env.pop("REDIS_PASSWORD", None)

    # Запускаем ARQ из текущего виртуального окружения.
    arq_executable = shutil.which("arq")

    if arq_executable is None:
        pytest.fail(
            "Команда arq не найдена. Проверь, что пакет arq установлен "
            "в активном виртуальном окружении.",
            pytrace=False,
        )

    worker_log = None
    worker_proc = None

    try:
        # Временный файл предотвращает переполнение PIPE,
        # если worker долго пишет логи.
        import tempfile

        worker_log = tempfile.TemporaryFile(mode="w+t")

        worker_proc = subprocess.Popen(
            [arq_executable, "app.tasks.WorkerSettings"],
            cwd=str(ROOT_DIR),
            env=worker_env,
            stdout=worker_log,
            stderr=subprocess.STDOUT,
            text=True,
        )

        # Даём ARQ время на запуск.
        time.sleep(3)

        if worker_proc.poll() is not None:
            worker_log.seek(0)
            logs = worker_log.read()

            pytest.fail(
                "ARQ worker завершился во время запуска.\n"
                f"Логи worker:\n{logs}",
                pytrace=False,
            )

        yield worker_proc

    finally:
        # Останавливаем worker после завершения интеграционных тестов.
        if worker_proc is not None and worker_proc.poll() is None:
            worker_proc.send_signal(signal.SIGTERM)

            try:
                worker_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                worker_proc.kill()
                worker_proc.wait(timeout=5)

        if worker_log is not None:
            worker_log.close()

        redis_client.close()


# ============================================================
# 5. Тестовая база данных
# ============================================================

@pytest_asyncio.fixture(scope="function")
async def db_engine():
    engine = create_async_engine(
        TEST_DATABASE_URL,
        poolclass=StaticPool,
        echo=False,
        future=True,
    )

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    try:
        yield engine

    finally:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)

        await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def db_session(db_engine):
    session_factory = sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with session_factory() as session:
        yield session

@pytest_asyncio.fixture(autouse=True)
async def patch_global_session_maker(monkeypatch, db_engine):
    """
    Подменяем глобальный session maker из app.core.database на тестовый,
    чтобы get_current_user (и все репозитории) ходили в SQLite,
    а не в настоящий Postgres.
    """
    from app.core import database as db_module

    factory = sessionmaker(bind=db_engine, class_=AsyncSession, expire_on_commit=False)

    # Пробуем все типичные имена, чтобы не зависеть от точного названия:
    for attr in ("async_session_maker", "AsyncSessionLocal", "SessionLocal", "session_factory"):
        if hasattr(db_module, attr):
            monkeypatch.setattr(db_module, attr, factory, raising=False)

    # Если в deps.py / репозиториях есть прямые импорты — патчим и их:
    import app.api.deps as deps_module
    for attr in ("async_session_maker", "AsyncSessionLocal", "SessionLocal", "session_factory"):
        if hasattr(deps_module, attr):
            monkeypatch.setattr(deps_module, attr, factory, raising=False)

    yield factory
# ============================================================
# 6. HTTP-клиент
# ============================================================

@pytest_asyncio.fixture(scope="function")
async def client(db_session):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)

    try:
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            follow_redirects=True,
        ) as async_client:
            yield async_client

    finally:
        app.dependency_overrides.pop(get_db, None)


# ============================================================
# 7. Регистрация и авторизация пользователей
# ============================================================

async def _register_and_login(
    client: AsyncClient,
    username: str,
    role: str,
) -> str:

    register_response = await client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": "StrongPass123!",
            "role": role,
        },
    )

    if register_response.status_code not in (200, 201):
        raise RuntimeError(
            f"Ошибка регистрации пользователя {username}: "
            f"{register_response.status_code}\n"
            f"{register_response.text}"
        )

    login_response = await client.post(
        "/api/v1/auth/login",
        json={
            "username": username,
            "password": "StrongPass123!",
        },
    )

    if login_response.status_code != 200:
        raise RuntimeError(
            f"Ошибка авторизации пользователя {username}: "
            f"{login_response.status_code}\n"
            f"{login_response.text}"
        )

    response_data = login_response.json()

    if "access_token" not in response_data:
        raise RuntimeError(
            f"В ответе авторизации отсутствует access_token: "
            f"{response_data}"
        )

    return response_data["access_token"]


@pytest_asyncio.fixture
async def student_token(client: AsyncClient) -> str:
    return await _register_and_login(
        client,
        "alice",
        "student",
    )


@pytest_asyncio.fixture
async def student2_token(client: AsyncClient) -> str:
    return await _register_and_login(
        client,
        "bob",
        "student",
    )


@pytest_asyncio.fixture
async def teacher_token(client: AsyncClient) -> str:
    return await _register_and_login(
        client,
        "prof_smith",
        "instructor",
    )


@pytest_asyncio.fixture
async def admin_token(client: AsyncClient) -> str:
    return await _register_and_login(
        client,
        "root",
        "admin",
    )


def make_auth_header(token: str) -> Dict[str, str]:
    """Формирует заголовок авторизации."""
    return {
        "Authorization": f"Bearer {token}",
    }


# ============================================================
# 8. Архивы для тестирования
# ============================================================

@pytest.fixture
def archives() -> Dict[str, Path]:
    return {
        "python_hello": ARCHIVES_DIR / "python_hello.zip",
        "python_fastapi": ARCHIVES_DIR / "python_fastapi.zip",
        "python_flask": ARCHIVES_DIR / "python_flask.zip",
        "c_hello": ARCHIVES_DIR / "c_hello.zip",
        "python_with_deps": ARCHIVES_DIR / "python_with_deps.zip",
    }


# ============================================================
# 9. Фикстура активной задачи
# ============================================================

@pytest_asyncio.fixture
async def active_task(
    client: AsyncClient,
    teacher_token: str,
) -> str:

    response = await client.post(
        "/api/v1/tasks/",
        headers=make_auth_header(teacher_token),
        json={
            "title": "Тестовая задача",
            "subject": "Python",
            "description": "Описание",
            "priority": int(TaskPriority.HOMEWORK),
            "status": "active",
        },
    )

    if response.status_code != 201:
        raise RuntimeError(
            f"Не удалось создать задачу: "
            f"{response.status_code}\n{response.text}"
        )

    return response.json()["id"]


# ============================================================
# 10. Мок ARQ для обычных тестов
# ============================================================

@pytest_asyncio.fixture(autouse=True)
async def mock_arq_pool(request):
    """
    Для обычных тестов создаёт MockPool.

    Для integration-тестов подключает настоящий Redis-пул,
    чтобы задачи действительно попадали в очередь ARQ.
    """

    previous_pool = getattr(app.state, "arq_pool", None)
    had_previous_pool = hasattr(app.state, "arq_pool")

    is_integration = request.node.get_closest_marker("integration") is not None

    if is_integration:
        from arq.connections import create_pool
        from app.workers.tasks import WorkerSettings

        pool = await create_pool(WorkerSettings.redis_settings)
        app.state.arq_pool = pool

        try:
            yield pool
        finally:
            await pool.close()

            if had_previous_pool:
                app.state.arq_pool = previous_pool
            elif hasattr(app.state, "arq_pool"):
                delattr(app.state, "arq_pool")

    else:

        class MockPool:
            async def enqueue_job(self, *args, **kwargs):

                class FakeJob:
                    job_id = "test-job-id"

                return FakeJob()

        app.state.arq_pool = MockPool()

        try:
            yield app.state.arq_pool
        finally:
            if had_previous_pool:
                app.state.arq_pool = previous_pool
            elif hasattr(app.state, "arq_pool"):
                delattr(app.state, "arq_pool")


# ============================================================
# 11. Подключение ARQ worker к интеграционным тестам
# ============================================================

def pytest_collection_modifyitems(config, items):
    """
    Интеграционные тесты требуют Podman и настоящего ARQ worker.
    Если Podman отсутствует, они помечаются как skipped.
    """

    podman_available = shutil.which("podman") is not None

    for item in items:
        if "integration" not in item.keywords:
            continue

        if not podman_available:
            item.add_marker(
                pytest.mark.skip(
                    reason="Podman не установлен или недоступен"
                )
            )
        else:
            # Запускаем session-scoped ARQ worker для integration-тестов.
            item.add_marker(
                pytest.mark.usefixtures("arq_worker")
            )
