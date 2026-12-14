from sqlalchemy import Column, Integer, String, DateTime, JSON, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base
from app.models.user import generate_uuid


class Submission(Base):
    __tablename__ = "submissions"

    id = Column(UUID(as_uuid=False), primary_key=True, default=generate_uuid, index=True)
    user_id = Column(UUID(as_uuid=False), ForeignKey("users.id"), nullable=False)
    task_id = Column(UUID(as_uuid=False), ForeignKey("tasks.id"), nullable=False)
    language = Column(String(20), nullable=False)
    project_name = Column(String(100), nullable=False)
    file_count = Column(Integer, default=0)
    total_size_bytes = Column(Integer, default=0)
    archive_path = Column(String(500), default="")

    # Статус как строка для гибкости (CodeStatus используется в бизнес-логике)
    status = Column(String(30), default="pending")

    arq_job_id = Column(String(100), index=True)
    execution_result = Column(JSON, nullable=True)
    execution_time_ms = Column(Integer, nullable=True)
    error_message = Column(String(1000), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Связи
    user = relationship("User", back_populates="submissions")
    task = relationship("Task", back_populates="submissions")

    def __repr__(self) -> str:
        return f"<Submission(id={self.id}, status={self.status}, language={self.language})>"