"""Тесты аутентификации"""
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_register_student(client: AsyncClient):
    resp = await client.post("/api/v1/auth/register", json={
        "username": "newbie", "password": "Secret123!", "role": "student"
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["username"] == "newbie"
    assert data["role"] == "student"
    assert "password" not in data  # не утекает хеш
    assert "password_hash" not in data


@pytest.mark.asyncio
async def test_register_instructor_by_admin(client: AsyncClient, admin_token: str):
    """Только админ может регистрировать преподавателей"""
    resp = await client.post(
        "/api/v1/auth/register",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"username": "prof_new", "password": "Secret123!", "role": "instructor"},
    )
    assert resp.status_code == 201


@pytest.mark.asyncio
async def test_register_duplicate_username(client: AsyncClient):
    await client.post("/api/v1/auth/register", json={
        "username": "dup", "password": "Pass12345!"
    })
    resp = await client.post("/api/v1/auth/register", json={
        "username": "dup", "password": "Another1!"
    })
    assert resp.status_code == 400
    assert "already exists" in resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_register_short_password(client: AsyncClient):
    resp = await client.post("/api/v1/auth/register", json={
        "username": "weak", "password": "123"
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_register_short_username(client: AsyncClient):
    resp = await client.post("/api/v1/auth/register", json={
        "username": "ab", "password": "StrongPass123!"
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_login_success(client: AsyncClient):
    await client.post("/api/v1/auth/register", json={
        "username": "login_user", "password": "MyPass123!"
    })
    resp = await client.post("/api/v1/auth/login", json={
        "username": "login_user", "password": "MyPass123!"
    })
    assert resp.status_code == 200
    assert "access_token" in resp.json()
    assert resp.json()["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient):
    await client.post("/api/v1/auth/register", json={
        "username": "user_x", "password": "Correct1!"
    })
    resp = await client.post("/api/v1/auth/login", json={
        "username": "user_x", "password": "Wrong1!"
    })
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_nonexistent_user(client: AsyncClient):
    resp = await client.post("/api/v1/auth/login", json={
        "username": "ghost", "password": "Any12345!"
    })
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_me_endpoint(client: AsyncClient, student_token: str):
    resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert resp.status_code == 200
    data = resp.json()

    # Проверяем, что вернулись корректные поля, а не конкретное имя
    assert "username" in data
    assert "role" in data
    assert data["role"] == "student"


@pytest.mark.asyncio
async def test_me_unauthorized(client: AsyncClient):
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401
    assert resp.headers.get("www-authenticate") == "Bearer"