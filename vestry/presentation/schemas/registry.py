"""
Schema Registry for Agent Events.

Automatically registers Pydantic models to OpenAPI schema,
even if they're not used in endpoint response_model.

This solves the "shadow model" problem where streaming response types
are not visible to frontend codegen tools.

Usage:
    @agent_event
    class LogChunk(BaseModel):
        type: Literal["log"] = "log"
        agent: str
        action: str

All decorated models will appear in /openapi.json components.schemas
for frontend codegen consumption.

Architecture:
    1. @agent_event decorator registers models at import time
    2. FastAPI startup calls inject_schemas_to_openapi()
    3. All registered models appear in OpenAPI components.schemas
    4. Frontend codegen (openapi-typescript, Orval) can generate types
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

from pydantic import TypeAdapter

from vestry.logging import get_logger

if TYPE_CHECKING:
    from pydantic import BaseModel
    from fastapi import FastAPI

logger = get_logger(__name__)

# Global registry: model_name -> model_class
_AGENT_EVENT_REGISTRY: dict[str, type["BaseModel"]] = {}

T = TypeVar("T", bound="BaseModel")


def agent_event(cls: type[T]) -> type[T]:
    """
    Decorator to register a Pydantic model as an Agent Event.

    These models will be automatically injected into OpenAPI schema
    at FastAPI startup, making them available for frontend codegen.

    The decorator is idempotent - registering the same class twice
    will not cause errors.

    Example:
        @agent_event
        class LogChunk(BaseModel):
            type: Literal["log"] = "log"
            agent: str
            action: str

    Args:
        cls: A Pydantic BaseModel subclass.

    Returns:
        The same class, unmodified.

    Raises:
        TypeError: If cls is not a Pydantic BaseModel.
    """
    from pydantic import BaseModel

    if not issubclass(cls, BaseModel):
        raise TypeError(
            f"@agent_event can only decorate Pydantic BaseModel subclasses. "
            f"Got: {cls.__name__} ({type(cls)})"
        )

    if cls.__name__ in _AGENT_EVENT_REGISTRY:
        # Already registered, skip
        return cls

    _AGENT_EVENT_REGISTRY[cls.__name__] = cls
    logger.debug(
        "agent_event_registered",
        model=cls.__name__,
        total_registered=len(_AGENT_EVENT_REGISTRY),
    )
    return cls


def get_registered_schemas() -> dict[str, dict]:
    """
    Get all registered agent event schemas as JSON Schema dicts.

    Returns:
        Dict mapping model name to its JSON Schema representation.
        Ready for injection into OpenAPI components.schemas.
    """
    schemas: dict[str, dict] = {}

    for name, model in _AGENT_EVENT_REGISTRY.items():
        try:
            # Generate JSON Schema with proper $ref format for OpenAPI
            schema = model.model_json_schema(
                ref_template="#/components/schemas/{model}"
            )
            schemas[name] = schema
        except Exception as e:
            logger.warning(
                "agent_event_schema_failed",
                model=name,
                error=str(e),
            )

    try:
        from vestry.runtime import RuntimeStreamEvent

        runtime_schema = TypeAdapter(RuntimeStreamEvent).json_schema(
            ref_template="#/components/schemas/{model}"
        )
        runtime_defs = runtime_schema.pop("$defs", {})
        for name, schema in runtime_defs.items():
            schemas.setdefault(name, schema)
        schemas.setdefault("RuntimeStreamEvent", runtime_schema)
    except Exception as e:
        logger.warning(
            "agent_event_schema_failed",
            model="RuntimeStreamEvent",
            error=str(e),
        )

    return schemas


def get_registered_models() -> dict[str, type["BaseModel"]]:
    """
    Get all registered model classes.

    Returns:
        Dict mapping model name to model class.
    """
    return _AGENT_EVENT_REGISTRY.copy()


def inject_schemas_to_openapi(app: "FastAPI") -> None:
    """
    Inject all registered agent event schemas into FastAPI's OpenAPI spec.

    This should be called after FastAPI app is created but before
    the first request (typically in a startup event or right after
    router registration).

    The injection works by modifying app.openapi_schema directly,
    ensuring the schemas appear in the generated /openapi.json.

    Args:
        app: The FastAPI application instance.
    """
    registered = get_registered_schemas()

    if not registered:
        logger.info("schema_injection_skipped", reason="no_registered_schemas")
        return

    # Force OpenAPI schema generation if not already done
    if app.openapi_schema is None:
        app.openapi_schema = app.openapi()

    # Ensure components.schemas exists
    if "components" not in app.openapi_schema:
        app.openapi_schema["components"] = {}
    if "schemas" not in app.openapi_schema["components"]:
        app.openapi_schema["components"]["schemas"] = {}

    # Inject registered schemas
    injected_count = 0
    for name, schema in registered.items():
        if name not in app.openapi_schema["components"]["schemas"]:
            app.openapi_schema["components"]["schemas"][name] = schema
            injected_count += 1
        else:
            logger.debug(
                "schema_already_exists",
                model=name,
                msg="Skipping injection, schema already in OpenAPI",
            )

    logger.info(
        "schema_injection_complete",
        injected=injected_count,
        total_registered=len(registered),
        total_schemas=len(app.openapi_schema["components"]["schemas"]),
    )


def clear_registry() -> None:
    """
    Clear the schema registry.

    Primarily used for testing.
    """
    _AGENT_EVENT_REGISTRY.clear()
    logger.debug("agent_event_registry_cleared")

