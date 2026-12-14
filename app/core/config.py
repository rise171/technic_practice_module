"""Конфигурация приложения"""
from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """Настройки приложения, загружаемые из переменных окружения"""
    # Диапазон портов для студенческих веб-приложений
    STUDENT_PORT_START: int = 9000
    STUDENT_PORT_END: int = 9999

    # Время жизни веб-приложения (секунды)
    WEB_APP_LIFETIME: int = 900

    # URL хоста (для генерации ссылок)
    APP_HOST: str = "127.0.0.1"
    # Database
    DB_USER: str
    DB_PASSWORD: str
    DB_NAME: str
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    
    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str
    
    # Application
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000
    DEBUG: bool = False
    
    # Podman
    PODMAN_TIMEOUT: int = 30
    PODMAN_MEMORY_LIMIT: str = "256m"
    PODMAN_CPU_LIMIT: str = "0.5"
    PODMAN_PIDS_LIMIT: int = 64
    
    # ARQ Worker
    ARQ_MAX_JOBS: int = 4
    ARQ_JOB_TIMEOUT: int = 1000
    ARQ_KEEP_RESULT: int = 3600
    ARQ_MAX_TRIES: int = 2

    JWT_SECRET: str = "change-me-in-production-please-2026"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120

    @property
    def DATABASE_URL(self) -> str:
        """Формирование URL для подключения к PostgreSQL"""
        return f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
    
    @property
    def REDIS_URL(self) -> str:
        """Формирование URL для подключения к Redis"""
        return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/0"
    
    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()