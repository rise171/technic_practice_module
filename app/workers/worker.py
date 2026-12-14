# app/workers/worker.py
from arq.connections import RedisSettings
from app.core.config import settings
from app.workers.tasks import check_code, stop_student_container

class WorkerSettings:
    functions = [check_code, stop_student_container]
    redis_settings = RedisSettings(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD,
        database=0,
    )
    max_jobs = 10
    job_timeout = 300
    keep_result = 3600
    max_tries = 3
    shutdown_timeout = 10