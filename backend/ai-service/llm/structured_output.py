"""Shared provider invocation and Pydantic structured-output validation."""

from __future__ import annotations

import logging
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.contracts import ModelRequest, ModelResponse
from llm.errors import (
    MalformedModelOutputError,
    ModelExecutionError,
    ModelTimeoutError,
    ProviderNotConfiguredError,
    UnexpectedModelProviderError,
)
from llm.provider import ModelProvider

TOutput = TypeVar("TOutput", bound=BaseModel)
_SAFE_FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_SAFE_ERROR_TYPE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _safe_validation_issues(
    error: ValidationError, output_model: type[BaseModel]
) -> tuple[dict[str, str], ...]:
    """Keep field paths/error codes only; never retain rejected values or text."""
    allowed_fields: set[str] = set()

    def collect_fields(value: object) -> None:
        if isinstance(value, dict):
            properties = value.get("properties")
            if isinstance(properties, dict):
                allowed_fields.update(
                    key for key in properties if isinstance(key, str)
                )
            for nested in value.values():
                collect_fields(nested)
        elif isinstance(value, list):
            for nested in value:
                collect_fields(nested)

    collect_fields(output_model.model_json_schema())
    issues: list[dict[str, str]] = []
    try:
        entries = error.errors(include_url=False, include_context=False, include_input=False)
    except TypeError:  # Defensive compatibility with supported Pydantic variants.
        entries = error.errors()
    for entry in entries[:20]:
        safe_parts: list[str] = []
        for part in entry.get("loc", ()):
            if type(part) is int and 0 <= part <= 10000:
                safe_parts.append(f"[{part}]")
            elif (
                isinstance(part, str)
                and _SAFE_FIELD.fullmatch(part)
                and part in allowed_fields
            ):
                safe_parts.append(("." if safe_parts else "") + part)
            else:
                safe_parts.append(".<field>")
        raw_type = entry.get("type")
        error_type = raw_type if isinstance(raw_type, str) and _SAFE_ERROR_TYPE.fullmatch(raw_type) else "validation_error"
        issues.append({"field_path": "".join(safe_parts) or "$", "error_type": error_type})
    return tuple(issues)


async def generate_structured_output(
    provider: ModelProvider | None,
    request: ModelRequest,
    output_model: type[TOutput],
    *,
    budget_scope: str | None = None,
    citation_ids: tuple[str, ...] | None = None,
) -> TOutput:
    """Call the provider and validate its content without exposing raw failures."""
    if provider is None:
        raise ProviderNotConfiguredError()

    schema = output_model.model_json_schema()
    if citation_ids is not None:
        # Constrain decoding to the same owner-validated IDs checked after generation.
        ids = schema["properties"]["evidence_ids"]
        ids["items"]["enum"] = list(citation_ids)
        ids["maxItems"] = min(len(citation_ids), ids["maxItems"])
        ids["uniqueItems"] = True
    provider_request = request.model_copy(
        update={
            "response_schema": schema,
            "budget_scope": budget_scope or request.budget_scope,
        }
    )
    try:
        response = await provider.generate(provider_request)
        if not isinstance(response, ModelResponse):
            response = ModelResponse.model_validate(response)
    except ModelExecutionError:
        raise
    except ValidationError as error:
        raise MalformedModelOutputError(
            validation_issues=_safe_validation_issues(error, ModelResponse)
        ) from None
    except TimeoutError:
        raise ModelTimeoutError() from None
    except Exception:
        raise UnexpectedModelProviderError() from None

    try:
        return output_model.model_validate_json(response.content)
    except ValidationError as error:
        issues = _safe_validation_issues(error, output_model)
        scope = provider_request.budget_scope
        if scope in ("task", "follow_up"):
            for issue in issues[:3]:
                field = issue["field_path"].split(".")[-1].split("[")[0]
                if field not in {"title", "description", "assignee_name", "due_date", "tasks",
                                 "followups", "subject", "body_html", "recipients", "name", "email"}:
                    field = "other"
                code = issue["error_type"]
                if code not in {"json_invalid", "missing", "extra_forbidden", "string_too_short",
                                "string_too_long", "value_error", "date_parsing"}:
                    code = "type" if code.endswith("_type") else "other"
                logging.getLogger(__name__).warning("invalid_%s_%s_%s", scope, field, code)
        raise MalformedModelOutputError(validation_issues=issues) from None


__all__ = ["generate_structured_output"]
