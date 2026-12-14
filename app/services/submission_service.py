"""Бизнес-логика управления отправками"""
from fastapi import HTTPException, UploadFile
import asyncio
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, List, Any
import os, zipfile, io, json
from datetime import datetime

from app.repositories.submission_repo import SubmissionRepository
from app.repositories.task_repo import TaskRepository
from app.core.config import settings
from app.workers.tasks import PRIORITY_MAP
from app.utils.podman_runner import PodmanRunner
from app.models.user import User
from app.models.enums import TaskStatus, CodeStatus
from app.api.deps import validate_uuid


class SubmissionService:
    def __init__(self, db: AsyncSession, arq_pool=None):
        self.db = db
        self.arq_pool = arq_pool
        self.repo = SubmissionRepository(db)
        self.task_repo = TaskRepository(db)

    async def create_submission(self, task_id, language, project_name, main_file,
                                run_command, compile_command, dependencies, web_mode,
                                archive: UploadFile, user: User):
        validate_uuid(task_id, "task_id")

        task = await self.task_repo.get_by_id(task_id)
        if not task or task.status != TaskStatus.ACTIVE:
            raise HTTPException(status_code=404 if not task else 400, detail="Task not found or inactive")

        supported_languages = ["c", "cpp", "python", "java"]
        if language not in supported_languages:
            raise HTTPException(400, f"Unsupported language. Supported: {', '.join(supported_languages)}")

        content = await archive.read()
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(413, detail="Archive size exceeds 10 MB limit")

        with zipfile.ZipFile(io.BytesIO(content), 'r') as zip_ref:
            file_count = len(zip_ref.namelist())

        submission = await self.repo.create({
            "user_id": user.id, "task_id": task.id, "language": language,
            "project_name": project_name, "file_count": file_count,
            "total_size_bytes": len(content), "status": "pending"
        })

        manifest = self._build_manifest(language, main_file, run_command, compile_command, dependencies, task)
        new_archive = self._inject_manifest(content, manifest)

        UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads")
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        archive_path = os.path.join(UPLOAD_DIR, f"submission_{submission.id}_{archive.filename}")

        with open(archive_path, 'wb') as f:
            f.write(new_archive.getvalue())
        os.chmod(archive_path, 0o644)

        await self.repo.update(submission, archive_path=archive_path)

        if self.arq_pool:
            arq_priority = PRIORITY_MAP.get(task.priority, 10)
            job = await self.arq_pool.enqueue_job(
                "check_code", submission.id, web_mode=web_mode,
                task_priority=arq_priority, _priority=arq_priority
            )
            await self.repo.update(submission, arq_job_id=job.job_id)

        return submission

    def _build_manifest(self, language, main_file, run_cmd, compile_cmd, deps, task):
        manifest = {
            "language": language, "main_file": main_file,
            "project_name": task.title, "task_id": task.id,
            "run_command": run_cmd or self._auto_run_cmd(language, main_file)
        }
        if compile_cmd or language in ["c", "cpp", "java"]:
            manifest["compile_command"] = compile_cmd or self._auto_compile_cmd(language, main_file)
        if deps:
            manifest["dependencies"] = [d.strip() for d in deps.split(",") if d.strip()]
        return manifest

    def _inject_manifest(self, original_content: bytes, manifest: dict) -> io.BytesIO:
        new_archive = io.BytesIO()
        with zipfile.ZipFile(new_archive, 'w', zipfile.ZIP_DEFLATED) as new_zip:
            with zipfile.ZipFile(io.BytesIO(original_content), 'r') as old_zip:
                for info in old_zip.infolist():
                    new_zip.writestr(info, old_zip.read(info.filename))
            new_zip.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        new_archive.seek(0)
        return new_archive

    async def get_access_link(self, submission_id: str, current_user: User):
        """Получить ссылку для доступа к запущенному веб-приложению (алгоритм из старого main.py)"""
        validate_uuid(submission_id, "submission_id")

        sub = await self.repo.get_by_id(submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found")

        # Проверка прав доступа (студент видит только свои)
        if current_user.role.value == "student" and sub.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied")

        # Проверка статуса (ссылка доступна только если контейнер запущен)
        if sub.status != "running":
            raise HTTPException(
                status_code=400,
                detail=f"Application is not running. Current status: {sub.status}"
            )

        exec_result = sub.execution_result or {}

        return {
            "submission_id": submission_id,
            "access_url": exec_result.get("access_url"),
            "expires_in_seconds": exec_result.get("expires_in", 0),
            "container_name": exec_result.get("container_name"),
            "warning": "This is a temporary link. The application will be stopped automatically."
        }

    async def stop_container(self, submission_id: str):
        """Принудительная остановка конкретного контейнера (алгоритм из старого main.py)"""
        validate_uuid(submission_id, "submission_id")

        sub = await self.repo.get_by_id(submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found")

        exec_result = sub.execution_result or {}
        container_name = exec_result.get("container_name")

        if not container_name:
            raise HTTPException(status_code=400, detail="Container name not found in execution result")

        # Останавливаем через PodmanRunner
        stop_result = await PodmanRunner.stop_container(sub.arq_job_id)

        if stop_result.get("status") != "stopped":
            raise HTTPException(
                status_code=500,
                detail=f"Failed to stop container: {stop_result.get('message')}"
            )

        # Обновляем статус в БД (используем строку, так как поле String(30))
        await self.repo.update(
            sub,
            status="completed",
            completed_at=datetime.utcnow(),
            execution_result=stop_result.get("execution_result", exec_result)
        )

        return {
            "message": f"Container {container_name} stopped successfully",
            "submission_id": submission_id,
            "port_released": stop_result.get("port")
        }

    async def stop_all_containers(self):
        """Массовая остановка всех активных студенческих контейнеров"""
        running_subs = await self.repo.get_running_submissions()

        if not running_subs:
            return {"message": "No running containers found"}

        stopped_count = 0
        errors = []

        for sub in running_subs:
            try:
                exec_result = sub.execution_result or {}
                job_id = sub.arq_job_id

                if job_id and exec_result.get("container_name"):
                    await PodmanRunner.stop_container(job_id)

                    await self.repo.update(
                        sub,
                        status="completed",
                        completed_at=datetime.utcnow()
                    )
                    stopped_count += 1
            except Exception as e:
                errors.append({
                    "submission_id": sub.id,
                    "error": str(e)
                })

        return {
            "total_found": len(running_subs),
            "successfully_stopped": stopped_count,
            "errors": errors,
            "message": f"Stopped {stopped_count}/{len(running_subs)} containers"  # <-- БЫЛО running_submissions
        }

    async def stop_user_containers(
            self,
            user_id: str,
            current_user: User
    ):
        """Остановка всех запущенных контейнеров конкретного пользователя"""

        validate_uuid(user_id, "user_id")

        # Проверка роли и прав доступа
        role = current_user.role.value

        if role not in ("student", "instructor", "admin"):
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions"
            )

        # Студент может остановить только собственные проекты
        if role == "student" and str(current_user.id) != str(user_id):
            raise HTTPException(
                status_code=403,
                detail="Students can stop only their own containers"
            )

        # Получаем все запущенные отправки пользователя
        running_submissions = await self.repo.get_running_by_user(user_id)

        if not running_submissions:
            return {
                "user_id": user_id,
                "total_found": 0,
                "successfully_stopped": 0,
                "errors": [],
                "message": "No running containers found"
            }

        stopped_count = 0
        errors = []

        for sub in running_submissions:
            try:
                # Используем существующий метод остановки
                await self.stop_container(sub.id)

                stopped_count += 1

            except Exception as e:
                errors.append({
                    "submission_id": sub.id,
                    "error": str(e)
                })

        return {
            "user_id": user_id,
            "total_found": len(running_submissions),
            "successfully_stopped": stopped_count,
            "errors": errors,
            "message": (
                f"Stopped {stopped_count}/"
                f"{len(running_submissions)} containers"
            )
        }

    async def get_all_submissions(self) -> List:
        """Получение всех отправок независимо от статуса"""
        return await self.repo.get_all()

    async def get_logs(self, submission_id: str, offset: int):
        """Инкрементальное получение логов контейнера (алгоритм из старого main.py)"""
        validate_uuid(submission_id, "submission_id")

        sub = await self.repo.get_by_id(submission_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found")

        exec_result = sub.execution_result or {}
        container_name = exec_result.get("container_name")

        # Если контейнера нет — возвращаем пустой ответ
        if not container_name:
            return {"logs": "", "offset": 0, "finished": True}

        try:
            # Читаем последние 100 строк логов через podman
            process = await asyncio.create_subprocess_exec(
                "/usr/bin/podman", "logs", "--tail", "100", container_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT
            )
            stdout, _ = await process.communicate()
            full_logs = stdout.decode('utf-8', errors='ignore')

            # Возвращаем только новую часть с учетом смещения
            new_logs = full_logs[offset:] if len(full_logs) > offset else ""

            # Определяем, завершился ли контейнер
            finished = sub.status in ("completed", "failed")

            return {
                "logs": new_logs,
                "offset": len(full_logs),
                "finished": finished,
                "status": sub.status
            }

        except Exception as e:
            return {"logs": f"Ошибка чтения логов: {e}", "offset": offset, "finished": False}

    @staticmethod
    def _auto_run_cmd(lang, file):
        cmds = {"python": f"python3 {file}", "c": "./main", "cpp": "./main", "java": f"java {file.replace('.java','')}"}
        return cmds.get(lang, "")

    @staticmethod
    def _auto_compile_cmd(lang, file):
        cmds = {"c": f"gcc -o /tmp/main {file} -lm", "cpp": f"g++ -o /tmp/main {file} -lm", "java": f"javac {file}"}
        return cmds.get(lang, "")

    async def get_submission(self, submission_id: str, current_user: User):
        validate_uuid(submission_id, "submission_id")
        sub = await self.repo.get_by_id(submission_id)
        if not sub:
            raise HTTPException(404, "Submission not found")
        if current_user.role.value == "student" and sub.user_id != current_user.id:
            raise HTTPException(403, "Access denied")
        return sub

    async def get_user_submissions(self, user_id: str) -> List:
        validate_uuid(user_id, "user_id")
        return await self.repo.get_by_user(user_id)