import enum


class CodeStatus(str, enum.Enum):
    PENDING = "pending"           # Ожидает в очереди
    PROCESSING = "processing"     # Выполняется воркером
    COMPLETED = "completed"       # Успешно завершена
    FAILED = "failed"             # Ошибка выполнения
    RUNNING = "running"           # Контейнер запущен (web_mode)
    TIMEOUT = "timeout"           # Превышен таймаут


class UserRole(str, enum.Enum):
    STUDENT = "student"
    INSTRUCTOR = "instructor"
    ADMIN = "admin"


class TaskPriority(int, enum.Enum):
    EXAM = 0
    CONTROL_WORK = 3
    HOMEWORK = 5
    PRACTICE = 10


class TaskStatus(str, enum.Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    DRAFT = "draft"