import pytest
import uuid
from app.repositories.task_repo import TaskRepository
from app.repositories.submission_repo import SubmissionRepository
from app.models.task import Task
from app.models.submission import Submission
from app.models.enums import TaskStatus

VALID_UUID = str(uuid.uuid4())


@pytest.mark.asyncio
async def test_task_repo_create_and_get(db_session):
    repo = TaskRepository(db_session)
    task = Task(title="Test Task", subject="Math", status=TaskStatus.ACTIVE, author_id=VALID_UUID)

    # 1. Создание
    created = await repo.create(task)
    assert created.id is not None

    # 2. Чтение по ID
    found = await repo.get_by_id(created.id)
    assert found.title == "Test Task"

    # 3. Обновление
    updated = await repo.update(found, title="Updated Title")
    assert updated.title == "Updated Title"

    # 4. Удаление
    await repo.delete(updated)
    assert await repo.get_by_id(created.id) is None


@pytest.mark.asyncio
async def test_task_repo_get_all_filtering(db_session):
    repo = TaskRepository(db_session)
    # Создаем черновик и активную задачу
    await repo.create(Task(title="Draft", subject="A", status=TaskStatus.DRAFT, author_id=VALID_UUID))
    await repo.create(Task(title="Active", subject="B", status=TaskStatus.ACTIVE, author_id=VALID_UUID))

    # Студент должен видеть только активные
    tasks_student = await repo.get_all(student_only=True)
    assert len(tasks_student) == 1
    assert tasks_student[0].title == "Active"

    # Преподаватель видит все
    tasks_all = await repo.get_all()
    assert len(tasks_all) == 2


@pytest.mark.asyncio
async def test_submission_repo_create_and_get(db_session):
    repo = SubmissionRepository(db_session)

    # Передаем словарь (dict), а не объект Submission
    data = {
        "user_id": VALID_UUID,
        "task_id": VALID_UUID,
        "language": "python",
        "project_name": "test",
        "status": "pending"
    }

    created = await repo.create(data)
    assert created.id is not None

    found = await repo.get_by_id(created.id)
    assert found.language == "python"

    # Тестируем получение отправок пользователя
    user_subs = await repo.get_by_user(VALID_UUID)
    assert len(user_subs) >= 1

@pytest.mark.asyncio
async def test_submission_repo_get_all(db_session):
    """Проверка получения всех отправок независимо от статуса"""

    repo = SubmissionRepository(db_session)

    user_id = str(uuid.uuid4())
    task_id = str(uuid.uuid4())

    statuses = ["pending", "running", "completed", "failed"]

    for i, status in enumerate(statuses):
        await repo.create({
            "user_id": user_id,
            "task_id": task_id,
            "language": "python",
            "project_name": f"Project {i}",
            "status": status
        })

    submissions = await repo.get_all()

    # Все четыре отправки должны присутствовать
    assert len(submissions) == 4

    found_statuses = {sub.status for sub in submissions}
    assert found_statuses == set(statuses)


@pytest.mark.asyncio
async def test_submission_repo_get_running_by_user(db_session):
    """Проверка получения только запущенных отправок пользователя"""

    repo = SubmissionRepository(db_session)

    user_id = str(uuid.uuid4())
    other_user_id = str(uuid.uuid4())
    task_id = str(uuid.uuid4())

    # Три отправки одного пользователя
    await repo.create({
        "user_id": user_id,
        "task_id": task_id,
        "language": "python",
        "project_name": "Running project",
        "status": "running"
    })

    await repo.create({
        "user_id": user_id,
        "task_id": task_id,
        "language": "cpp",
        "project_name": "Completed project",
        "status": "completed"
    })

    await repo.create({
        "user_id": user_id,
        "task_id": task_id,
        "language": "java",
        "project_name": "Pending project",
        "status": "pending"
    })

    # Запущенная отправка другого пользователя
    await repo.create({
        "user_id": other_user_id,
        "task_id": task_id,
        "language": "python",
        "project_name": "Other project",
        "status": "running"
    })

    running = await repo.get_running_by_user(user_id)

    assert len(running) == 1
    assert running[0].project_name == "Running project"
    assert running[0].status == "running"
    assert all(sub.user_id == user_id for sub in running)


@pytest.mark.asyncio
async def test_submission_repo_get_running_by_user_empty(db_session):
    """Проверка отсутствия запущенных отправок"""

    repo = SubmissionRepository(db_session)

    user_id = str(uuid.uuid4())

    result = await repo.get_running_by_user(user_id)

    assert result == []
