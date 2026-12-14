from pydantic import BaseModel
from typing import Optional

from app.schemas.submission import ExecutionResult


class TaskStatusResponse(BaseModel):
    job_id: str
    status: str
    message: str
    result: Optional[ExecutionResult] = None


class MessageResponse(BaseModel):
    message: str


class ErrorResponse(BaseModel):
    detail: str