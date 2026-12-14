"""Тесты CRUD для задач"""
import pytest
from httpx import AsyncClient

from app.models import TaskPriority
from tests.conftest import make_auth_header


@pytest.mark.asyncio
async def test_instructor_creates_task(client, teacher_token):
    from app.models import TaskPriority

    resp = await client.post(
        "/api/v1/tasks/",
        headers=make_auth_header(teacher_token),
        json={
            "title": "Лабораторная №1",
            "subject": "Python",
            "description": "Написать REST API",
            "priority": int(TaskPriority.HOMEWORK),
            "status": "active",
        },
    )
    assert resp.status_code == 201, f"Ошибка создания задачи: {resp.text}"
    data = resp.json()
    assert data["title"] == "Лабораторная №1"
    # ИСПРАВЛЕНИЕ: Pydantic V2 возвращает int для IntEnum
    assert data["priority"] == 5
    assert "author_id" in data


@pytest.mark.asyncio
async def test_student_cannot_create_task(client, student_token):
    resp = await client.post(
        "/api/v1/tasks/",  # <-- ТРЕЙЛИНГ СЛЭШ
        headers=make_auth_header(student_token),
        json={"title": "Hack", "subject": "x"},
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_list_tasks_student_sees_only_active(client, student_token, teacher_token):
    await client.post("/api/v1/tasks/", headers=make_auth_header(teacher_token), json={"title": "Draft task", "subject": "x", "status": "draft"})
    await client.post("/api/v1/tasks/", headers=make_auth_header(teacher_token), json={"title": "Active task", "subject": "x", "status": "active"})

    resp = await client.get("/api/v1/tasks/", headers=make_auth_header(student_token))
    assert resp.status_code == 200
    titles = [t["title"] for t in resp.json()]
    assert "Active task" in titles
    assert "Draft task" not in titles


@pytest.mark.asyncio
async def test_update_task_by_author(client, teacher_token):
    create = await client.post("/api/v1/tasks/", headers=make_auth_header(teacher_token), json={"title": "Old", "subject": "x", "status": "active"})
    assert create.status_code == 201
    task_id = create.json()["id"]

    resp = await client.put(
        f"/api/v1/tasks/{task_id}",  # <-- ТРЕЙЛИНГ СЛЭШ
        headers=make_auth_header(teacher_token),
        json={"title": "New Title"},
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "New Title"


@pytest.mark.asyncio
async def test_delete_task(client, teacher_token):
    create = await client.post("/api/v1/tasks/", headers=make_auth_header(teacher_token), json={"title": "ToDelete", "subject": "x", "status": "active"})
    assert create.status_code == 201
    task_id = create.json()["id"]

    resp = await client.delete(
        f"/api/v1/tasks/{task_id}",  # <-- ТРЕЙЛИНГ СЛЭШ
        headers=make_auth_header(teacher_token),
    )
    assert resp.status_code == 204

    get = await client.get(f"/api/v1/tasks/{task_id}", headers=make_auth_header(teacher_token))
    assert get.status_code == 404


@pytest.mark.asyncio
async def test_invalid_uuid_returns_400(client, student_token):
    resp = await client.get("/api/v1/tasks/1", headers=make_auth_header(student_token))
    assert resp.status_code in (400, 422)
    detail = resp.json().get("detail", "")
    assert "UUID" in str(detail) or "uuid" in str(detail).lower()


@pytest.mark.asyncio
async def test_task_with_future_deadline(client, teacher_token):
    resp = await client.post(
        "/api/v1/tasks/",  # <-- ТРЕЙЛИНГ СЛЭШ
        headers=make_auth_header(teacher_token),
        json={"title": "Future", "subject": "x", "deadline": "2027-12-31T23:59:59Z", "status": "active"},
    )
    assert resp.status_code == 201
    assert resp.json()["deadline"].startswith("2027")