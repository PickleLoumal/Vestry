"""Native System One Choice client; never routes through a chat completion."""

from __future__ import annotations

import json
import time
from typing import Annotated, Any, Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from vestry.config import get_settings
from vestry.infrastructure.ai_usage import record_ai_usage
from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    inference_unavailable_error,
    managed_inference,
)
from vestry.runtime.provider_credentials import resolve_provider_api_key

API_BASE = "https://api.typesafe.ai/v1"
Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
# Conservative UTF-8 byte bounds for the native 32k/64k token budgets. Packing
# callers and the transport must count the same serialized state/questions.
MAX_QUESTION_CONTEXT_BYTES = 30_000
MAX_REQUEST_CONTEXT_BYTES = 60_000


def context_bytes(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode())


class TypeSafeError(RuntimeError):
    """User-facing message retains the actual upstream failure as its cause."""

    provider = "typesafe"


class ChoiceQuestion(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    type: Literal["choice"] = "choice"
    instructions: str = Field(min_length=1)
    criteria: dict[str, str | dict[str, JsonValue] | list[JsonValue] | None] = Field(
        min_length=2, max_length=255
    )


class ChoiceAnswer(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    type: Literal["choice"]
    choice: str
    probabilities: dict[str, Probability]
    confidence: Probability


class Usage(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class Evaluation(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    model: str
    answers: dict[str, ChoiceAnswer]
    usage: Usage


class TypeSafeClient:
    def __init__(
        self,
        *,
        timeout: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
        http: httpx.AsyncClient | None = None,
    ):
        self._timeout = timeout
        self._transport = transport
        self._http = http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    async def evaluate(
        self,
        *,
        model: str,
        state: dict[str, Any],
        questions: dict[str, ChoiceQuestion],
        scenario: str = "transaction_suggestions",
    ) -> Evaluation:
        key = resolve_provider_api_key(
            "typesafe", deployment_fallback=get_settings().typesafe_api_key
        )
        if not key:
            raise inference_unavailable_error(
                TypeSafeError("Add a TypeSafe API key in AI providers to use Jev.")
            )
        if not questions:
            raise TypeSafeError("TypeSafe requires at least one question.")
        payload = {
            "model": model,
            "state": state,
            "questions": {
                name: question.model_dump() for name, question in questions.items()
            },
        }
        # UTF-8 bytes conservatively bound token count, including non-Latin input.
        state_size = context_bytes(state)
        sizes = [context_bytes(q.model_dump()) for q in questions.values()]
        if (
            state_size + max(sizes) > MAX_QUESTION_CONTEXT_BYTES
            or state_size + sum(sizes) > MAX_REQUEST_CONTEXT_BYTES
        ):
            raise TypeSafeError("TypeSafe candidates exceed the model context limit.")
        attempt_id = "typesafe-attempt:" + uuid4().hex
        started = time.perf_counter()
        client = self._http or inference_http_client(
            "typesafe",
            timeout=httpx.Timeout(self._timeout, connect=min(5.0, self._timeout)),
            follow_redirects=False,
            transport=self._transport,
        )
        try:
            response = await client.post(
                f"{API_BASE}/systemone",
                json=payload,
                headers={"Authorization": f"Bearer {key}"},
            )
        except httpx.TimeoutException as exc:
            error = TypeSafeError("TypeSafe timed out. Please retry.")
            error.model = model
            error.diagnostics = {
                "stage": "fact_selection",
                "request_body": payload,
                "timeout_seconds": self._timeout,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
            }
            raise error from exc
        except httpx.HTTPError as exc:
            error = TypeSafeError("Could not reach TypeSafe. Please retry.")
            error.model = model
            error.diagnostics = {
                "stage": "fact_selection",
                "request_body": payload,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
            }
            raise error from exc
        finally:
            if self._http is None:
                await client.aclose()
        if not response.is_success:
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                message = (
                    (
                        "Vestry AI could not authorize this evaluation request."
                        if managed_inference()
                        else "TypeSafe rejected the API key. Update it in AI providers."
                    )
                    if response.status_code in {401, 403}
                    else "TypeSafe is busy. Please retry shortly."
                    if response.status_code in {429, 529}
                    else "TypeSafe could not evaluate this request. Please retry."
                )
                error = TypeSafeError(message)
                error.model = model
                error.status_code = response.status_code
                error.diagnostics = {
                    "stage": "fact_selection",
                    "request_body": payload,
                    "elapsed_ms": round((time.perf_counter() - started) * 1000),
                }
                raise error from exc
        try:
            raw = response.json()
            usage = Usage.model_validate(raw["usage"])
            response_model = raw["model"]
            if response_model != model:
                raise ValueError("Unexpected model")
            # Account for billable responses even if answers fail validation.
            await record_ai_usage(
                provider="typesafe",
                model=response_model,
                usage=usage.model_dump(),
                metadata={"usage_scenario": scenario},
                provider_request_id=response.headers.get("x-request-id")
                or raw.get("request_id")
                or attempt_id,
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
            result = Evaluation.model_validate(raw)
            if result.answers.keys() != questions.keys():
                raise ValueError("Unexpected question IDs")
            for name, answer in result.answers.items():
                criteria = questions[name].criteria
                if (
                    answer.choice not in criteria
                    or answer.probabilities.keys() != criteria.keys()
                ):
                    raise ValueError("Unexpected candidate IDs")
                # Jev 1.13 rounds its probabilities: frozen live responses include
                # totals of 0.99. Permit small roundoff, not arbitrary raw scores.
                if abs(sum(answer.probabilities.values()) - 1) > 0.020001:
                    raise ValueError("Invalid probability distribution")
                # Jev 1.13 quantizes its reported distribution. Live multi-option
                # replies can select 0.11 while another option reports 0.12.
                # Allow one reported precision step, not arbitrary disagreement.
                if (
                    max(answer.probabilities.values())
                    - answer.probabilities[answer.choice]
                    > 0.010001
                ):
                    raise ValueError("Choice is not the highest probability")
            return result
        except (ValueError, KeyError, TypeError, ValidationError) as exc:
            error = TypeSafeError(
                "TypeSafe returned an invalid decision response. Please retry."
            )
            error.model = model
            error.diagnostics = {
                "stage": "fact_selection",
                "request_body": payload,
                "response_body": response.text,
                "response_headers": dict(response.headers),
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
            }
            raise error from exc
