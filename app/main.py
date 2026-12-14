"""Главный файл FastAPI приложения"""
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app.core.lifespan import lifespan
from app.api.v1.router import api_router


def custom_openapi(app: FastAPI):
    if app.openapi_schema:
        return app.openapi_schema

    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )

    openapi_schema["components"]["securitySchemes"] = {
        "BearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
    }

    for path in openapi_schema["paths"]:
        if not path.startswith("/api/v1/auth"):
            for method in openapi_schema["paths"][path]:
                openapi_schema["paths"][path][method]["security"] = [{"BearerAuth": []}]

    app.openapi_schema = openapi_schema
    return openapi_schema


app = FastAPI(
    title="Code Checker API",
    description="Модуль автоматической проверки студенческих программ",
    version="1.0.0",
    lifespan=lifespan
)

app.openapi = lambda: custom_openapi(app)

# Подключение роутеров v1
app.include_router(api_router, prefix="/api/v1")


@app.get("/")
async def root():
    return {"message": "Code Checker API", "docs": "/docs", "health": "/api/v1/health"}


@app.get("/api/v1/health")
async def health_check():
    from datetime import datetime
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat(), "version": "1.0.0"}