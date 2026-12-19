"""Sanitized model execution failure categories."""

from __future__ import annotations


class ModelExecutionError(Exception):
    """Base failure safe to pass within the AI Service boundary."""

    safe_message = "Model execution failed."

    def __init__(self) -> None:
        super().__init__(self.safe_message)


class ProviderNotConfiguredError(ModelExecutionError):
    safe_message = "No model provider is configured."


class ModelProviderUnavailableError(ModelExecutionError):
    safe_message = "The model provider is unavailable."


class ModelTimeoutError(ModelExecutionError):
    safe_message = "The model request timed out."


class MalformedModelOutputError(ModelExecutionError):
    safe_message = "The model returned output that did not match the required structure."

    def __init__(self, *, validation_issues: tuple[dict[str, str], ...] = ()) -> None:
        # These diagnostics contain only sanitized field paths and validator
        # error codes. Never retain rejected values or Pydantic error text.
        self.validation_issues = tuple(
            {"field_path": item["field_path"], "error_type": item["error_type"]}
            for item in validation_issues
            if isinstance(item, dict)
            and isinstance(item.get("field_path"), str)
            and isinstance(item.get("error_type"), str)
        )
        super().__init__()


class ModelRequestRejectedError(ModelExecutionError):
    safe_message = "The model provider rejected the request."


class ModelBudgetUnverifiedError(ModelExecutionError):
    safe_message = "The model request was blocked because its token budget cannot be verified."


class ModelBudgetExceededError(ModelExecutionError):
    safe_message = "The model request exceeds its verified token budget."


class UnexpectedModelProviderError(ModelExecutionError):
    safe_message = "The model provider failed unexpectedly."


__all__ = [
    "MalformedModelOutputError",
    "ModelBudgetExceededError",
    "ModelBudgetUnverifiedError",
    "ModelExecutionError",
    "ModelProviderUnavailableError",
    "ModelRequestRejectedError",
    "ModelTimeoutError",
    "ProviderNotConfiguredError",
    "UnexpectedModelProviderError",
]
