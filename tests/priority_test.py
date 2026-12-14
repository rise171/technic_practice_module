"""Тесты приоритизации очереди ARQ"""
import pytest
from pathlib import Path
from unittest.mock import MagicMock

from tests.conftest import make_auth_header

ARCHIVES_DIR = Path(__file__).parent / "data_tests"


# ============================================================
# Мок Redis (redis.asyncio)
# ============================================================

class FakeAsyncRedis:
    """Минимальный in-memory мок redis.asyncio.Redis."""

    def __init__(self):
        self.zsets: dict[str, dict[str, float]] = {}

    async def ping(self):
        return True

    async def zadd(self, name, mapping):
        z = self.zsets.setdefault(name, {})
        z.update({k: float(v) for k, v in mapping.items()})
        return len(mapping)

    async def zrange(self, name, start=0, end=-1, withscores=False):
        items = sorted(self.zsets.get(name, {}).items(), key=lambda kv: kv[1])
        sliced = items[start:end if end != -1 else None]
        return [(m, s) for m, s in sliced] if withscores else [m for m, _ in sliced]

    async def delete(self, *names):
        for n in names:
            self.zsets.pop(n, None)
        return len(names)

    async def aclose(self):
        return None


@pytest.fixture
def fake_redis(monkeypatch):
    """Подменяет redis.asyncio.from_url на фейковый клиент."""
    fake = FakeAsyncRedis()

    import redis.asyncio as aioredis
    monkeypatch.setattr(aioredis, "from_url", lambda *a, **kw: fake)
    yield fake


# ============================================================
# Тесты
# ============================================================

@pytest.mark.asyncio
async def test_priority_map_exists():
    from app.workers.tasks import PRIORITY_MAP
    from app.models import TaskPriority
    assert PRIORITY_MAP[TaskPriority.EXAM] == 0
    assert PRIORITY_MAP[TaskPriority.CONTROL_WORK] == 3
    assert PRIORITY_MAP[TaskPriority.HOMEWORK] == 5
    assert PRIORITY_MAP[TaskPriority.PRACTICE] == 10


@pytest.mark.asyncio
async def test_exam_has_highest_priority_value():
    from app.models import TaskPriority
    assert int(TaskPriority.EXAM) < int(TaskPriority.HOMEWORK)


@pytest.mark.asyncio
async def test_enqueue_uses_priority(client, student_token, teacher_token):
    """Проверяем, что экзамену передается _priority=0"""
    from app.models import TaskPriority

    exam = await client.post(
        "/api/v1/tasks/",
        headers=make_auth_header(teacher_token),
        json={
            "title": "Final",
            "subject": "Python",
            "priority": int(TaskPriority.EXAM),
            "status": "active",
        },
    )
    assert exam.status_code == 201, f"Не удалось создать задачу: {exam.text}"
    exam_id = exam.json()["id"]

    captured_kwargs = {}

    async def mock_enqueue(*args, **kwargs):
        captured_kwargs.update(kwargs)
        job_mock = MagicMock()
        job_mock.job_id = "test-job-id"
        return job_mock

    # Мокируем enqueue_job через monkeypatch на app.state
    from app.main import app
    original_pool = getattr(app.state, "arq_pool", None)

    class MockPool:
        enqueue_job = staticmethod(mock_enqueue)

    app.state.arq_pool = MockPool()

    try:
        archive_path = ARCHIVES_DIR / "app1.zip"
        with open(archive_path, "rb") as f:
            resp = await client.post(
                "/api/v1/submissions",
                headers=make_auth_header(student_token),
                data={
                    "task_id": exam_id,
                    "language": "python",
                    "project_name": "exam_test",
                    "main_file": "main.py",
                },
                files={"archive": ("a.zip", f, "application/zip")},
            )

        assert resp.status_code == 200, f"Не удалось отправить проект: {resp.text}"
        priority = captured_kwargs.get("_priority") or captured_kwargs.get("task_priority")
        assert priority == 0, f"Ожидался приоритет 0, получен {priority}"
    finally:
        if original_pool is not None:
            app.state.arq_pool = original_pool
        elif hasattr(app.state, "arq_pool"):
            delattr(app.state, "arq_pool")


@pytest.mark.asyncio
async def test_homework_has_priority_5(client, student_token, teacher_token):
    """Проверяем, что домашке передается _priority=5"""
    from app.models import TaskPriority

    hw = await client.post(
        "/api/v1/tasks/",
        headers=make_auth_header(teacher_token),
        json={
            "title": "HW",
            "subject": "Python",
            "priority": int(TaskPriority.HOMEWORK),
            "status": "active",
        },
    )
    assert hw.status_code == 201, f"Не удалось создать задачу: {hw.text}"
    hw_id = hw.json()["id"]

    captured_kwargs = {}

    async def mock_enqueue(*args, **kwargs):
        captured_kwargs.update(kwargs)
        job_mock = MagicMock()
        job_mock.job_id = "test-job-id"
        return job_mock

    from app.main import app
    original_pool = getattr(app.state, "arq_pool", None)

    class MockPool:
        enqueue_job = staticmethod(mock_enqueue)

    app.state.arq_pool = MockPool()

    try:
        archive_path = ARCHIVES_DIR / "app1.zip"
        with open(archive_path, "rb") as f:
            resp = await client.post(
                "/api/v1/submissions",
                headers=make_auth_header(student_token),
                data={
                    "task_id": hw_id,
                    "language": "python",
                    "project_name": "hw",
                    "main_file": "main.py",
                },
                files={"archive": ("a.zip", f, "application/zip")},
            )

        assert resp.status_code == 200, f"Не удалось отправить проект: {resp.text}"
        priority = captured_kwargs.get("_priority") or captured_kwargs.get("task_priority")
        assert priority == 5, f"Ожидался приоритет 5, получен {priority}"
    finally:
        if original_pool is not None:
            app.state.arq_pool = original_pool
        elif hasattr(app.state, "arq_pool"):
            delattr(app.state, "arq_pool")


@pytest.mark.asyncio
async def test_priority_ordering_in_redis(fake_redis):
    """Проверяем порядок задач в ZSET по score (priority) на моке Redis."""
    from app.workers.tasks import PRIORITY_MAP
    from app.models import TaskPriority

    r = fake_redis

    # ARQ кладёт задачи в ZSET: ZADD с score = priority.
    await r.zadd(
        "arq:queue",
        {
            "job_practice": PRIORITY_MAP[TaskPriority.PRACTICE],       # 10
            "job_exam": PRIORITY_MAP[TaskPriority.EXAM],               # 0
            "job_homework": PRIORITY_MAP[TaskPriority.HOMEWORK],       # 5
            "job_control": PRIORITY_MAP[TaskPriority.CONTROL_WORK],    # 3
        },
    )

    ordered = await r.zrange("arq:queue", 0, -1)
    assert ordered == ["job_exam", "job_control", "job_homework", "job_practice"]

    ordered_with_scores = await r.zrange("arq:queue", 0, -1, withscores=True)
    assert ordered_with_scores == [
        ("job_exam", 0.0),
        ("job_control", 3.0),
        ("job_homework", 5.0),
        ("job_practice", 10.0),
    ]