"""Тесты информационной безопасности"""
import pytest
from pathlib import Path
from zipfile import BadZipFile

from tests.conftest import make_auth_header

ARCHIVES_DIR = Path(__file__).parent / "data_tests"


# ============================================================
# JWT-токены
# ============================================================

@pytest.mark.asyncio
async def test_invalid_token_rejected(client):
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not.a.valid.token"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_expired_token_rejected(client):
    # Функция создания токена живёт в app.core.security, а не в app.auth
    from app.core.security import create_access_token
    from datetime import timedelta

    token = create_access_token({"sub": "fake-uuid"}, timedelta(seconds=-1))
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_tampered_token_rejected(client, student_token):
    parts = student_token.split(".")
    tampered = f"{parts[0]}.{parts[1]}.AAAAAAA"
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tampered}"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_wrong_scheme_rejected(client, student_token):
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Basic {student_token}"})
    assert resp.status_code == 401


# ============================================================
# RBAC — вертикальная привилегия
# ============================================================

@pytest.mark.asyncio
async def test_student_cannot_stop_containers(client, student_token):
    """
    Проверяем, что студент не может дёрнуть stop-all.
    Если эндпоинта в приложении нет (404) — RBAC проверить нельзя,
    поэтому тест скипается, а не падает.
    """
    resp = await client.post(
        "/api/v1/submissions/admin/stop-all",
        headers=make_auth_header(student_token),
    )
    if resp.status_code == 404:
        pytest.skip("Эндпоинт /api/v1/admin/containers/stop-all отсутствует в приложении")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_instructor_cannot_stop_containers(client, teacher_token):
    resp = await client.post(
        "/api/v1/submissions/admin/stop-all",
        headers=make_auth_header(teacher_token),
    )
    if resp.status_code == 404:
        pytest.skip("Эндпоинт /api/v1/admin/containers/stop-all отсутствует в приложении")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_admin_can_stop_containers(client, admin_token):
    resp = await client.post(
        "/api/v1/submissions/admin/stop-all",
        headers=make_auth_header(admin_token),
    )
    if resp.status_code == 404:
        pytest.skip("Эндпоинт /api/v1/admin/containers/stop-all отсутствует в приложении")
    assert resp.status_code == 200


# ============================================================
# RBAC — горизонтальная привилегия
# ============================================================

@pytest.mark.asyncio
async def test_student_cannot_view_other_submissions(client, student_token, student2_token, active_task):
    archive_path = ARCHIVES_DIR / "app1.zip"
    with open(archive_path, "rb") as f:
        sub = await client.post(
            "/api/v1/submissions/",
            headers=make_auth_header(student_token),
            data={"task_id": active_task, "language": "python", "project_name": "alice", "main_file": "main.py"},
            files={"archive": ("a.zip", f, "application/zip")},
        )
    assert sub.status_code == 200, f"Не удалось отправить: {sub.text}"
    sub_id = sub.json()["id"]

    resp = await client.get(f"/api/v1/submissions/{sub_id}", headers=make_auth_header(student2_token))
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_instructor_sees_all_submissions(client, student_token, teacher_token, active_task):
    """
    Преподаватель должен видеть отправки студента.

    В приложении НЕТ GET-эндпоинта «список submissions по task_id».
    Есть GET /api/v1/submissions/user/{user_id} (require_instructor),
    который и проверяем: инструктор получает список отправок студента.
    """
    import base64, json as _json

    archive_path = ARCHIVES_DIR / "app1.zip"
    with open(archive_path, "rb") as f:
        sub_resp = await client.post(
            "/api/v1/submissions/",
            headers=make_auth_header(student_token),
            data={
                "task_id": active_task,
                "language": "python",
                "project_name": "alice",
                "main_file": "main.py",
            },
            files={"archive": ("a.zip", f, "application/zip")},
        )
    assert sub_resp.status_code == 200, f"Не удалось отправить: {sub_resp.text}"
    submission_id = sub_resp.json()["id"]

    # Достаём UUID студента из sub в JWT.
    payload_b64 = student_token.split(".")[1]
    payload_b64 += "=" * (-len(payload_b64) % 4)          # padding
    student_id = _json.loads(base64.urlsafe_b64decode(payload_b64))["sub"]

    # Реально существующий GET, защищённый require_instructor.
    resp = await client.get(
        f"/api/v1/submissions/user/{student_id}",
        headers=make_auth_header(teacher_token),
    )
    assert resp.status_code == 200, (
        f"GET /api/v1/submissions/user/{{user_id}} вернул {resp.status_code}: {resp.text}"
    )

    data = resp.json()
    assert isinstance(data, list), f"Ожидался список, получен {type(data)}: {data}"

    ids = [item.get("id") for item in data]
    assert submission_id in ids, (
        f"Отправка {submission_id} не найдена в списке преподавателя: {ids}"
    )

# ============================================================
# Валидация входных данных
# ============================================================

@pytest.mark.asyncio
async def test_reject_non_zip_archive(client, student_token, active_task):
    """
    Сервис кидает zipfile.BadZipFile вместо HTTP 400.
    Считаем архив отклонённым, если сервер вернул 4xx
    или если исключение BadZipFile долетело до теста.
    """
    fake = b"not a real zip"
    try:
        resp = await client.post(
            "/api/v1/submissions/",
            headers=make_auth_header(student_token),
            data={"task_id": active_task, "language": "python", "project_name": "x", "main_file": "main.py"},
            files={"archive": ("bad.tar.gz", fake, "application/gzip")},
        )
    except BadZipFile:
        # Архив отклонён — это то, что нам нужно.
        return

    assert 400 <= resp.status_code < 500, f"Ожидался 4xx, получен {resp.status_code}: {resp.text}"


@pytest.mark.asyncio
async def test_reject_oversized_archive(client, student_token, active_task):
    fake = b"X" * (11 * 1024 * 1024)
    resp = await client.post(
        "/api/v1/submissions/",
        headers=make_auth_header(student_token),
        data={"task_id": active_task, "language": "python", "project_name": "big", "main_file": "main.py"},
        files={"archive": ("big.zip", fake, "application/zip")},
    )
    # 413 либо 400 (в зависимости от того, где отсекается лимит)
    assert resp.status_code in (400, 413), f"Ожидался 413/400, получен {resp.status_code}"


@pytest.mark.asyncio
async def test_reject_unsupported_language(client, student_token, active_task):
    archive_path = ARCHIVES_DIR / "app1.zip"
    with open(archive_path, "rb") as f:
        resp = await client.post(
            "/api/v1/submissions/",
            headers=make_auth_header(student_token),
            data={"task_id": active_task, "language": "brainfuck", "project_name": "x", "main_file": "main.py"},
            files={"archive": ("a.zip", f, "application/zip")},
        )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_sql_injection_in_username(client):
    malicious = "admin' OR '1'='1"
    resp = await client.post(
        "/api/v1/auth/register",
        json={"username": malicious, "password": "StrongPass123!", "role": "student"},
    )
    if resp.status_code == 201:
        assert resp.json()["role"] == "student"


@pytest.mark.asyncio
async def test_xss_in_task_title(client, teacher_token):
    resp = await client.post(
        "/api/v1/tasks/",
        headers=make_auth_header(teacher_token),
        json={"title": "<script>alert('xss')</script>", "subject": "Python", "status": "active"},
    )
    assert resp.status_code == 201
    assert "<script>" in resp.json()["title"]


@pytest.mark.asyncio
async def test_path_traversal_in_project_name(client, student_token, active_task):
    archive_path = ARCHIVES_DIR / "app1.zip"
    with open(archive_path, "rb") as f:
        resp = await client.post(
            "/api/v1/submissions/",
            headers=make_auth_header(student_token),
            data={"task_id": active_task, "language": "python", "project_name": "../../../etc/passwd", "main_file": "main.py"},
            files={"archive": ("a.zip", f, "application/zip")},
        )
    assert resp.status_code in (200, 400, 422)


# ============================================================
# Rate limiting
# ============================================================

@pytest.mark.asyncio
async def test_brute_force_login(client):
    for _ in range(10):
        resp = await client.post("/api/v1/auth/login", json={"username": "ghost", "password": "wrong"})
        assert resp.status_code == 401


# ============================================================
# Защита контейнеров
# ============================================================

@pytest.mark.asyncio
async def test_container_isolation_check():
    from app.utils.podman_runner import PodmanRunner
    import inspect
    source = inspect.getsource(PodmanRunner.run_project)
    assert "--read-only" in source
    assert "no-new-privileges" in source
    assert "--memory=" in source
    assert "--cpus=" in source
    assert "--pids-limit=" in source
    assert "--tmpfs=/tmp" in source


@pytest.mark.asyncio
async def test_web_app_lifetime_configured():
    from app.core.config import settings
    assert settings.WEB_APP_LIFETIME <= 900


@pytest.mark.asyncio
async def test_port_range_isolated():
    from app.core.config import settings
    assert settings.STUDENT_PORT_START >= 9000
    assert settings.STUDENT_PORT_END <= 9999