from enum import Enum


class TaskStatus(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class ModelCallStatus(str, Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILED_PERMANENT = "failed_permanent"
    FAILED_RETRIES = "failed_retries"
