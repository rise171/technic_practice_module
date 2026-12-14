"""Задачи ARQ для асинхронной обработки проверок"""
import logging
from datetime import datetime

from arq.connections import RedisSettings, create_pool

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models import Submission, CodeStatus, TaskPriority
from app.utils.podman_runner import PodmanRunner

logger = logging.getLogger("arq.worker")


# Маппинг типа задания на приоритет ARQ (0 — наивысший)
PRIORITY_MAP = {
    TaskPriority.EXAM: 0,
    TaskPriority.CONTROL_WORK: 3,
    TaskPriority.HOMEWORK: 5,
    TaskPriority.PRACTICE: 10,
}


async def check_code(
    ctx: dict,
    submission_id: int,
    web_mode: bool = False,
    task_priority: int = 10,
    **kwargs,
):
    logger.info(
        f"[check_code] start: submission_id={submission_id}, "
        f"web_mode={web_mode}, priority={task_priority}"
    )

    async with AsyncSessionLocal() as session:
        submission = await session.get(Submission, submission_id)
        if not submission:
            logger.error(f"[check_code] submission {submission_id} not found")
            return {"status": "error", "message": "Submission not found"}

        # Обновляем статус
        submission.status = "processing"
        await session.commit()

        try:
            # Запуск проекта в Podman
            execution_result = await PodmanRunner.run_project(
                archive_path=submission.archive_path,
                language=submission.language,
                timeout=settings.PODMAN_TIMEOUT,
                job_id=submission.arq_job_id,
                web_mode=web_mode,
            )

            # Сохраняем результат
            submission.execution_result = execution_result
            submission.execution_time_ms = execution_result.get("execution_time_ms", 0)

            if execution_result.get("status") == "running":
                submission.status = CodeStatus.RUNNING
            elif execution_result.get("status") == "success":
                submission.status = CodeStatus.COMPLETED
            else:
                submission.status = CodeStatus.FAILED
                submission.error_message = execution_result.get("stderr", "")

            submission.completed_at = datetime.utcnow()
            await session.commit()

            # Если web_mode — планируем автоматическую остановку через N секунд
            if web_mode and execution_result.get("status") == "running":
                redis_settings = RedisSettings(
                    host=settings.REDIS_HOST,
                    port=settings.REDIS_PORT,
                    password=settings.REDIS_PASSWORD,
                )
                async with await create_pool(redis_settings) as redis:
                    await redis.enqueue_job(
                        "stop_student_container",
                        submission.arq_job_id,
                        _defer_by=settings.WEB_APP_LIFETIME,
                    )
                    logger.info(
                        f"[check_code] scheduled stop for "
                        f"{submission.arq_job_id} in {settings.WEB_APP_LIFETIME}s"
                    )

            logger.info(
                f"[check_code] finished: submission_id={submission_id}, "
                f"status={submission.status}"
            )
            return execution_result

        except Exception as e:
            logger.exception(f"[check_code] error for submission {submission_id}")
            submission.status = CodeStatus.FAILED
            submission.error_message = str(e)
            submission.completed_at = datetime.utcnow()
            await session.commit()
            return {"status": "error", "message": str(e)}


async def stop_student_container(ctx: dict, job_id: str):
    logger.info(f"[stop_container] start: job_id={job_id}")

    result = await PodmanRunner.stop_container(job_id)
    logger.info(f"[stop_container] result: {result}")

    # Обновляем статус в БД — ищем по arq_job_id, а не по id
    async with AsyncSessionLocal() as session:
        from sqlalchemy import select

        stmt = select(Submission).where(Submission.arq_job_id == job_id)
        result_db = await session.execute(stmt)
        submission = result_db.scalar_one_or_none()

        if submission and submission.status == CodeStatus.RUNNING:
            submission.status = CodeStatus.COMPLETED
            submission.completed_at = datetime.utcnow()
            await session.commit()
            logger.info(f"[stop_container] submission {submission.id} marked COMPLETED")
        else:
            logger.warning(
                f"[stop_container] submission not found or not RUNNING "
                f"for job_id={job_id}"
            )

    return result


class WorkerSettings:
    functions = [check_code, stop_student_container]

    redis_settings = RedisSettings(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD,
        database=0,
    )

    # Ограничения воркера
    max_jobs = settings.ARQ_MAX_JOBS
    job_timeout = settings.ARQ_JOB_TIMEOUT
    keep_result = settings.ARQ_KEEP_RESULT
    max_tries = settings.ARQ_MAX_TRIES

    # Таймаут graceful shutdown
    shutdown_timeout = 10
