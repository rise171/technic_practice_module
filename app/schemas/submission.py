from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime

from app.schemas.enums import LanguageEnum


class SubmissionCreate(BaseModel):
    task_id: str = Field(..., description="UUID задания")
    language: LanguageEnum
    project_name: str = Field(..., min_length=1, max_length=100)
    run_command: Optional[str] = None
    compile_command: Optional[str] = None
    dependencies: Optional[str] = Field(
        None,
        description="Зависимости через запятую: fastapi,uvicorn"
    )
    web_mode: bool = False


class ExecutionResult(BaseModel):
    status: str = Field(..., description="running | success | error | timeout")
    stdout: str = ""
    stderr: str = ""
    return_code: int = 0
    execution_time_ms: int = 0
    access_url: Optional[str] = None
    container_name: Optional[str] = None
    port: Optional[int] = None
    expires_in: Optional[int] = None


class SubmissionResponse(BaseModel):
    id: str
    user_id: str
    task_id: str
    language: str
    project_name: str
    file_count: int = 0
    total_size_bytes: int = 0
    status: str
    arq_job_id: Optional[str] = None
    execution_result: Optional[ExecutionResult] = None
    execution_time_ms: Optional[int] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class SubmissionListResponse(BaseModel):
    total: int
    items: List[SubmissionResponse]