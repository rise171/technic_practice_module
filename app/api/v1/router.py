"""Агрегатор всех роутеров версии v1"""
from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.tasks import router as tasks_router
from app.api.v1.submissions import router as submissions_router

# Создаем главный роутер для всей версии v1
api_router = APIRouter()

# Подключаем модульные роутеры
# Обратите внимание: у самих модульных роутеров уже есть prefix="/auth", "/tasks" и т.д.
# Поэтому здесь мы НЕ добавляем лишний префикс, чтобы избежать дублирования путей
api_router.include_router(auth_router)
api_router.include_router(tasks_router)
api_router.include_router(submissions_router)