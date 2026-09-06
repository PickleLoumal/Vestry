"""Stateless multimodal inference over the existing Electron provider registry.

No transaction fields, tools, session persistence or domain writes live here.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.infrastructure.clients.response_turn_adapter import extract_response_text
from vestry.orchestrator.chat_model_modes import (
    provider_options_for_chat_model_mode,
    resolve_chat_turn_model,
)
from vestry.presentation.dependencies.ai import (
    AIRequestRoute,
    AIRequestRuntime,
    get_ai_request_runtime,
)
from vestry.runtime.image_input import (
    MAX_IMAGE_DATA_URL_CHARS,
    canonical_image_data_url,
)
from vestry.runtime.model_routing.catalog import DEFAULT_VISION_MODEL
from vestry.runtime.providers import get_runtime_provider_registry


class AITextInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["input_text"] = "input_text"
    text: str = Field(min_length=1, max_length=1 << 20)


class AIImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["input_image"] = "input_image"
    image_url: str = Field(max_length=MAX_IMAGE_DATA_URL_CHARS)
    detail: Literal["auto", "low", "high", "original"] = "original"

    _image = field_validator("image_url")(canonical_image_data_url)


class AIInputMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["system", "developer", "user", "assistant"]
    content: (
        Annotated[str, Field(min_length=1, max_length=1 << 20)]
        | list[Annotated[AITextInput | AIImageInput, Field(discriminator="type")]]
    ) = Field(min_length=1)

    @model_validator(mode="after")
    def image_role(self):
        if (
            isinstance(self.content, list)
            and any(isinstance(part, AIImageInput) for part in self.content)
            and self.role not in {"user", "developer"}
        ):
            raise ValueError("images must be in user or developer messages")
        return self


class AIResponseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: str = DEFAULT_VISION_MODEL.model
    effort: str = "low"
    input: list[AIInputMessage] = Field(min_length=1, max_length=100)
    instructions: str | None = Field(default=None, max_length=1 << 20)
    response_format: Literal["text", "json_object"] = "text"
    max_output_tokens: int = Field(default=4096, gt=0)

    @model_validator(mode="after")
    def input_size(self):
        images = [
            part.image_url
            for item in self.input
            if isinstance(item.content, list)
            for part in item.content
            if isinstance(part, AIImageInput)
        ]
        if sum(map(len, images)) > MAX_IMAGE_DATA_URL_CHARS:
            raise ValueError("images exceed the combined 20 MiB upload limit")
        return self


class AIResponse(BaseModel):
    id: str
    status: Literal["completed"]
    output: list[dict[str, Any]]
    output_text: str
    usage: dict[str, Any]


router = APIRouter(route_class=AIRequestRoute)


@router.post("/responses", response_model=AIResponse)
async def create_response(
    request: AIResponseRequest,
    runtime: Annotated[AIRequestRuntime, Depends(get_ai_request_runtime)],
) -> AIResponse:
    try:
        profile = resolve_chat_turn_model(request.model, request.effort)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_model", "message": str(exc)}
        ) from exc
    with runtime.scope("other"):
        provider = get_runtime_provider_registry().resolve(
            provider=profile.provider,
            provider_model=profile.provider_model,
        )
        response = await provider.client.create(
            model=profile.provider_model,
            input=[item.model_dump() for item in request.input],
            instructions=request.instructions,
            text={"format": {"type": request.response_format}},
            max_output_tokens=request.max_output_tokens,
            extra_body={
                "provider_options": provider_options_for_chat_model_mode(profile.id)
            },
            stream=False,
        )
    return AIResponse(
        id=response["id"],
        status=response["status"],
        output=response.get("output", []),
        output_text=extract_response_text(response),
        usage=response.get("usage", {}),
    )
