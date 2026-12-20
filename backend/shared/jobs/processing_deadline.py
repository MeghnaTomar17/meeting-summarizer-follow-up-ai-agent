"""Monotonic execution budget shared by the worker and its in-process agents."""
from contextvars import ContextVar

JOB_SECONDS = 780
deadline: ContextVar[float | None] = ContextVar("processing_deadline", default=None)
