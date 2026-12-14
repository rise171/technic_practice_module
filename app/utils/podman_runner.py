"""Утилита для запуска кода в изолированных контейнерах Podman"""
import asyncio
import tempfile
import shutil
import os
import json
import random
from typing import Dict, Any
from app.core.config import settings


class PodmanRunner:
    """Класс для запуска многофайловых проектов в контейнерах Podman"""
    
    LANGUAGE_IMAGES = {
        "c": "gcc:latest",
        "cpp": "gcc:latest",
        "python": "python:3.11-slim",
        "java": "openjdk:17-slim"
    }
    
    LANGUAGE_COMMANDS = {
        "python": """
            cd /workspace
            MAIN_FILE=$(find . -maxdepth 3 -name "*.py" -type f | head -n 1)
            if [ -z "$MAIN_FILE" ]; then
                echo "ERROR: No Python file found"
                exit 1
            fi
            echo "Running: $MAIN_FILE"
            PYTHONPATH=/workspace:/deps python3 "$MAIN_FILE"
        """,
        "c": """
            cd /workspace
            MAIN_FILE=$(find . -maxdepth 3 -name "*.c" -type f | head -n 1)
            if [ -z "$MAIN_FILE" ]; then
                echo "ERROR: No C file found"
                exit 1
            fi
            echo "Compiling: $MAIN_FILE"
            gcc -o /tmp/main "$MAIN_FILE" -lm 2>&1
            if [ $? -eq 0 ]; then
                /tmp/main
            else
                echo "COMPILATION_ERROR"
                exit 1
            fi
        """,
        "cpp": """
            cd /workspace
            MAIN_FILE=$(find . -maxdepth 3 -name "*.cpp" -type f | head -n 1)
            if [ -z "$MAIN_FILE" ]; then
                echo "ERROR: No C++ file found"
                exit 1
            fi
            echo "Compiling: $MAIN_FILE"
            g++ -o /tmp/main "$MAIN_FILE" -lm 2>&1
            if [ $? -eq 0 ]; then
                /tmp/main
            else
                echo "COMPILATION_ERROR"
                exit 1
            fi
        """,
        "java": """
            cd /workspace
            find . -maxdepth 3 -name "*.java" -type f -exec javac {} + 2>&1
            if [ $? -ne 0 ]; then
                echo "COMPILATION_ERROR"
                exit 1
            fi
            MAIN_CLASS=$(find . -name "*.class" -type f | head -n 1 | sed 's|./||' | sed 's|.class$||')
            if [ -z "$MAIN_CLASS" ]; then
                echo "ERROR: No Java class found"
                exit 1
            fi
            echo "Running: $MAIN_CLASS"
            java "$MAIN_CLASS"
        """
    }
    
    # Глобальное хранилище занятых портов и контейнеров
    _used_ports = set()
    _active_containers = {}  # job_id -> {port, container_name}
    
    @staticmethod
    def _get_free_port() -> int:
        """Получить свободный порт из диапазона"""
        port_start = settings.STUDENT_PORT_START
        port_end = settings.STUDENT_PORT_END
        
        for _ in range(100):
            port = random.randint(port_start, port_end)
            if port not in PodmanRunner._used_ports:
                PodmanRunner._used_ports.add(port)
                return port
        
        raise RuntimeError(f"No free ports in range {port_start}-{port_end}")
    
    @staticmethod
    def _release_port(port: int):
        """Освободить порт"""
        PodmanRunner._used_ports.discard(port)
    
    @staticmethod
    async def _extract_archive(archive_path: str, dest_dir: str):
        """Распаковка ZIP-архива"""
        import zipfile
        
        def extract():
            with zipfile.ZipFile(archive_path, 'r') as zip_ref:
                zip_ref.extractall(dest_dir)
        
        await asyncio.get_event_loop().run_in_executor(None, extract)
    
    @staticmethod
    async def _run_command(cmd: list, timeout: int) -> Dict[str, Any]:
        """Вспомогательный метод для запуска команды"""
        start_time = asyncio.get_event_loop().time()
        
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )
            
            execution_time = int((asyncio.get_event_loop().time() - start_time) * 1000)
            
            return {
                "status": "success" if process.returncode in (0, 124) else "error",
                "stdout": stdout.decode("utf-8", errors="ignore"),
                "stderr": stderr.decode("utf-8", errors="ignore"),
                "return_code": process.returncode,
                "execution_time_ms": execution_time
            }
            
        except (asyncio.TimeoutError, TimeoutError):
            try:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass
            
            execution_time = int((asyncio.get_event_loop().time() - start_time) * 1000)
            
            return {
                "status": "timeout",
                "stdout": "",
                "stderr": "Time limit exceeded",
                "return_code": -1,
                "execution_time_ms": execution_time
            }
    
    @staticmethod
    async def run_project(
        archive_path: str,
        language: str,
        timeout: int = None,
        job_id: str = None,
        web_mode: bool = False
    ) -> Dict[str, Any]:
        """
        Запуск проекта в контейнере Podman
        
        Args:
            archive_path: Путь к ZIP-архиву
            language: Язык программирования
            timeout: Таймаут выполнения
            job_id: ID задачи (для web_mode)
            web_mode: Если True - запускаем веб-приложение с пробросом порта
        """
        if timeout is None:
            timeout = settings.PODMAN_TIMEOUT
            
        temp_dir = tempfile.mkdtemp(prefix="checker_")
        deps_dir = tempfile.mkdtemp(prefix="deps_")
        
        # Для web_mode генерируем порт и имя контейнера
        student_port = None
        container_name = None
        
        if web_mode:
            student_port = PodmanRunner._get_free_port()
            container_name = f"student-{job_id}" if job_id else f"student-{random.randint(1000, 9999)}"
        
        try:
            # Распаковка архива
            await PodmanRunner._extract_archive(archive_path, temp_dir)
            
            # Читаем манифест
            manifest_path = os.path.join(temp_dir, "manifest.json")
            manifest = None
            
            if os.path.exists(manifest_path):
                with open(manifest_path, 'r') as f:
                    manifest = json.load(f)
            
            # Определяем команды
            if manifest:
                run_command = manifest.get("run_command")
                compile_command = manifest.get("compile_command")
                dependencies = manifest.get("dependencies", [])
            else:
                run_command = PodmanRunner.LANGUAGE_COMMANDS.get(language)
                compile_command = None
                dependencies = []
            
            # Получаем образ
            image = PodmanRunner.LANGUAGE_IMAGES.get(language)
            if not image:
                return {
                    "status": "error",
                    "stdout": "",
                    "stderr": f"Unsupported language: {language}",
                    "return_code": -1,
                    "execution_time_ms": 0
                }
            
            # === ЭТАП 1: Установка зависимостей (только для Python) ===
            if language == "python" and (dependencies or os.path.exists(os.path.join(temp_dir, "requirements.txt"))):
                if os.path.exists(os.path.join(temp_dir, "requirements.txt")):
                    pip_cmd = "pip install -r /workspace/requirements.txt --target /deps"
                else:
                    deps_str = " ".join(dependencies)
                    pip_cmd = f"pip install {deps_str} --target /deps"
                
                install_cmd = [
                    "podman", "run", "--rm",
                    "-v", f"{temp_dir}:/workspace:ro",
                    "-v", f"{deps_dir}:/deps",
                    image,
                    "/bin/sh", "-c", pip_cmd
                ]
                
                install_result = await PodmanRunner._run_command(install_cmd, timeout=300)
                
                if install_result["status"] != "success":
                    if web_mode:
                        PodmanRunner._release_port(student_port)
                    return {
                        "status": "error",
                        "stdout": install_result["stdout"],
                        "stderr": f"Failed to install dependencies:\n{install_result['stderr']}",
                        "return_code": install_result["return_code"],
                        "execution_time_ms": install_result["execution_time_ms"]
                    }
            
            # === ЭТАП 2: Выполнение кода ===
            if language == "python":
                env_setup = "export PATH=/deps/bin:$PATH && export PYTHONPATH=/workspace:/deps:$PYTHONPATH && "
            else:
                env_setup = ""
            
            if compile_command and run_command:
                full_command = f"{env_setup}{compile_command} && {run_command}"
            elif run_command:
                full_command = f"{env_setup}{run_command}"
            else:
                full_command = f"{env_setup}{PodmanRunner.LANGUAGE_COMMANDS.get(language, 'echo error')}"

            if web_mode:
                # === РЕЖИМ ВЕБ-ПРИЛОЖЕНИЯ ===
                # Используем bridge-сеть с явным пробросом порта

                exec_cmd = [
                    "podman", "run",
                    "--name", container_name,

                    "--log-driver", "k8s-file",
                    # 1. Сначала проброс порта (критически важно!)
                    "-p", f"127.0.0.1:{student_port}:8000",

                    # 2. Потом изолированная сеть
                    "--network", "checker-net",

                    # 3. Остальные флаги безопасности
                    "--security-opt", "no-new-privileges:true",
                    f"--memory={settings.PODMAN_MEMORY_LIMIT}",
                    f"--cpus={settings.PODMAN_CPU_LIMIT}",
                    f"--pids-limit={settings.PODMAN_PIDS_LIMIT}",
                    "--read-only",
                    f"--tmpfs=/tmp:size=64M",
                    "-v", f"{temp_dir}:/workspace:ro",
                    "-v", f"{deps_dir}:/deps:ro",
                    image,
                    "/bin/sh", "-c", full_command
                ]

                # Запускаем в фоне
                process = await asyncio.create_subprocess_exec(
                    *exec_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )

                # Ждём 3 секунды, чтобы uvicorn поднялся
                await asyncio.sleep(3)

                # Проверяем, что процесс жив
                if process.returncode is not None:
                    stdout, stderr = await process.communicate()
                    PodmanRunner._release_port(student_port)
                    return {
                        "status": "error",
                        "stdout": stdout.decode("utf-8", errors="ignore"),
                        "stderr": stderr.decode("utf-8", errors="ignore"),
                        "return_code": process.returncode,
                        "execution_time_ms": 0,
                        "access_url": None
                    }

                # Сохраняем информацию о контейнере
                PodmanRunner._active_containers[job_id] = {
                    "port": student_port,
                    "container_name": container_name,
                    "process": process,
                    "temp_dir": temp_dir,
                    "deps_dir": deps_dir
                }

                # Генерируем URL с IP WSL2
                import subprocess
                try:
                    wsl_ip = subprocess.check_output(["hostname", "-I"]).decode().strip().split()[0]
                    access_url = f"http://{wsl_ip}:{student_port}/"
                except Exception:
                    access_url = f"http://127.0.0.1:{student_port}/"

                return {
                    "status": "running",
                    "stdout": "",
                    "stderr": "",
                    "return_code": 0,
                    "execution_time_ms": 0,
                    "access_url": access_url,
                    "container_name": container_name,
                    "port": student_port,
                    "expires_in": settings.WEB_APP_LIFETIME
                }
                
            else:
                # === РЕЖИМ КОНСОЛЬНОГО ПРИЛОЖЕНИЯ (как раньше) ===
                # ПРАВИЛЬНЫЙ ПОРЯДОК АРГУМЕНТОВ ДЛЯ WEB_MODE
                exec_cmd = [
                    "podman", "run",
                    "--name", container_name,
                    "--log-driver", "k8s-file",
                    # 1. Сначала проброс порта (критически важно!)
                    "-p", f"127.0.0.1:{student_port}:8000", 
                    
                    # 2. Потом сеть
                    "--network", "checker-net",
                    
                    # 3. Остальные флаги безопасности
                    "--security-opt", "no-new-privileges:true",
                    f"--memory={settings.PODMAN_MEMORY_LIMIT}",
                    f"--cpus={settings.PODMAN_CPU_LIMIT}",
                    f"--pids-limit={settings.PODMAN_PIDS_LIMIT}",
                    "--read-only",
                    f"--tmpfs=/tmp:size=64M",
                    "-v", f"{temp_dir}:/workspace:ro",
                    "-v", f"{deps_dir}:/deps:ro",
                    image,
                    "/bin/sh", "-c", full_command
                ]
                
                return await PodmanRunner._run_command(exec_cmd, timeout=timeout)
                
        except Exception as e:
            if web_mode and student_port:
                PodmanRunner._release_port(student_port)
            return {
                "status": "error",
                "stdout": "",
                "stderr": f"Internal error: {str(e)}",
                "return_code": -1,
                "execution_time_ms": 0
            }
        finally:
            # Для консольного режима удаляем временные файлы сразу
            # Для web_mode - удаление произойдёт в stop_container
            if not web_mode:
                shutil.rmtree(temp_dir, ignore_errors=True)
                shutil.rmtree(deps_dir, ignore_errors=True)

    @staticmethod
    async def stop_container(job_id: str) -> Dict[str, Any]:
        """Гарантированная остановка и удаление контейнера"""
        container_info = PodmanRunner._active_containers.get(job_id)

        if container_info:
            container_name = container_info["container_name"]
            port = container_info["port"]
            temp_dir = container_info.get("temp_dir")
            deps_dir = container_info.get("deps_dir")
        else:
            container_name = f"student-{job_id}"
            port = None
            temp_dir = None
            deps_dir = None

        try:
            # 1. Проверяем существование контейнера
            check_proc = await asyncio.create_subprocess_exec(
                "/usr/bin/podman", "ps", "-a", "--filter", f"name=^{container_name}$",
                "--format", "{{.Names}}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            out, _ = await check_proc.communicate()

            if not out or container_name.encode() not in out:
                return {"status": "not_found", "message": f"{container_name} does not exist"}

            # 2. ПРИНУДИТЕЛЬНАЯ ОСТАНОВКА (SIGKILL)
            kill_proc = await asyncio.create_subprocess_exec(
                "/usr/bin/podman", "kill", "-s", "KILL", container_name
            )
            await kill_proc.wait()  # <-- await здесь обязателен!

            # 3. УДАЛЕНИЕ КОНТЕЙНЕРА
            rm_proc = await asyncio.create_subprocess_exec(
                "/usr/bin/podman", "rm", "-f", container_name
            )
            await rm_proc.wait()  # <-- и здесь тоже!

            # 4. ОСВОБОЖДЕНИЕ ПОРТА И ОЧИСТКА
            if port is not None:
                PodmanRunner._release_port(port)

            for d in [temp_dir, deps_dir]:
                if d and os.path.exists(d):
                    shutil.rmtree(d, ignore_errors=True)

            PodmanRunner._active_containers.pop(job_id, None)

            return {
                "status": "stopped",
                "container_name": container_name,
                "port": port
            }

        except Exception as e:
            return {"status": "error", "message": str(e)}