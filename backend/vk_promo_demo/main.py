"""Development-only HTTP slice, single process, no accounts, no live actions."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .domain import (
    IDEMPOTENCY_KEY,
    MAX_BUDGET,
    MIN_BUDGET,
    DomainError,
    Status,
    normalize_community_post,
)


class CreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    object_url: Annotated[str, Field(strict=True, max_length=128)]
    budget_minor: Annotated[int, Field(strict=True, ge=MIN_BUDGET, le=MAX_BUDGET)]


class PromotionRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: UUID
    object_url: str
    canonical_post_id: str
    budget_minor: int
    currency: Literal["RUB"] = "RUB"
    status: Status = Status.AWAITING_PAYMENT
    version: int = 1


@dataclass(frozen=True, slots=True)
class Replay:
    fingerprint: tuple[str, int]
    response: PromotionRequest


class DemoRepository:
    """One synthetic workspace; all state is removed on process restart."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._by_id: dict[UUID, PromotionRequest] = {}
        self._by_post: set[str] = set()
        self._replays: dict[str, Replay] = {}

    def add(self, data: CreateRequest, key: str) -> PromotionRequest:
        if not IDEMPOTENCY_KEY.fullmatch(key):
            raise DomainError("invalid_idempotency_key", "Неверный формат Idempotency-Key.", 422)
        post_id = normalize_community_post(data.object_url)
        fingerprint = (post_id, data.budget_minor)
        with self._lock:
            replay = self._replays.get(key)
            if replay is not None:
                if replay.fingerprint != fingerprint:
                    raise DomainError("idempotency_conflict", "Ключ уже использован для другой заявки.")
                return replay.response
            if post_id in self._by_post:
                raise DomainError("active_duplicate", "В демонстрационном кабинете уже есть заявка на эту запись.")
            item = PromotionRequest(
                id=uuid4(), object_url=data.object_url, canonical_post_id=post_id, budget_minor=data.budget_minor
            )
            self._by_id[item.id] = item
            self._by_post.add(post_id)
            self._replays[key] = Replay(fingerprint, item)
            return item

    def get(self, request_id: UUID) -> PromotionRequest:
        with self._lock:
            item = self._by_id.get(request_id)
        if item is None:
            raise DomainError("request_not_found", "Заявка не найдена.", 404)
        return item


def create_app() -> FastAPI:
    app = FastAPI(title="VK Promo Cabinet — local demo", version="0.1.0")
    repository = DemoRepository()

    @app.exception_handler(DomainError)
    def domain_error(_: Request, error: DomainError) -> JSONResponse:
        return JSONResponse(status_code=error.status, content={"error": {"code": error.code, "message": error.message}})

    @app.exception_handler(RequestValidationError)
    def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
        location = error.errors()[0]["loc"]
        field = str(location[-1]) if location else None
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "invalid_input", "message": "Проверьте поля запроса.", "field": field}},
        )

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": "demo"}

    @app.post("/v1/demo/requests", status_code=201, response_model=PromotionRequest)
    def add(
        data: CreateRequest, idempotency_key: Annotated[str, Header(alias="Idempotency-Key")]
    ) -> PromotionRequest:
        return repository.add(data, idempotency_key)

    @app.get("/v1/demo/requests/{request_id}", response_model=PromotionRequest)
    def get(request_id: UUID) -> PromotionRequest:
        return repository.get(request_id)

    return app


app = create_app()
