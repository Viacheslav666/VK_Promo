"""Pure rules for the local demo. No VK or payment integrations."""
from __future__ import annotations

import re
from enum import StrEnum

MIN_BUDGET = 10_000
MAX_BUDGET = 10_000_000
POST_URL = re.compile(r"https://vk[.]com/(wall-[1-9][0-9]{0,18}_[1-9][0-9]{0,18})")
IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9_.:-]{1,128}")


class DomainError(ValueError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def normalize_community_post(url: str) -> str:
    matched = POST_URL.fullmatch(url)
    if not matched:
        raise DomainError(
            "invalid_object_url", "Нужна прямая ссылка на запись сообщества: https://vk.com/wall-123_456.", 422
        )
    return matched[1]


class Status(StrEnum):
    AWAITING_PAYMENT = "awaiting_payment"
    SUBMITTED = "submitted"
    REVIEWING = "reviewing"
    APPROVED = "approved"
    LAUNCHING = "launching"
    ACTIVE = "active"
    STOP_REQUESTED = "stop_requested"
    RECONCILING = "reconciling"
    NEEDS_REVIEW = "needs_review"
    COMPLETED = "completed"
    CANCELED = "canceled"
    REJECTED = "rejected"


TERMINAL = frozenset({Status.COMPLETED, Status.CANCELED, Status.REJECTED})
_TRANSITIONS = {
    Status.AWAITING_PAYMENT: {Status.SUBMITTED, Status.CANCELED},
    Status.SUBMITTED: {Status.REVIEWING, Status.CANCELED},
    Status.REVIEWING: {Status.APPROVED, Status.REJECTED, Status.CANCELED},
    Status.APPROVED: {Status.LAUNCHING, Status.CANCELED},
    Status.LAUNCHING: {Status.ACTIVE, Status.NEEDS_REVIEW},
    Status.ACTIVE: {Status.STOP_REQUESTED, Status.RECONCILING, Status.NEEDS_REVIEW},
    Status.STOP_REQUESTED: {Status.RECONCILING, Status.NEEDS_REVIEW},
    Status.RECONCILING: {Status.COMPLETED, Status.CANCELED, Status.NEEDS_REVIEW},
    Status.NEEDS_REVIEW: {Status.ACTIVE, Status.STOP_REQUESTED, Status.RECONCILING, Status.CANCELED},
}


def validate_transition(
    current: Status,
    target: Status,
    *,
    payment_confirmed: bool = False,
    review_confirmed: bool = False,
    campaign_confirmed: bool = False,
    cancellation_requested: bool = False,
    final_report_confirmed: bool = False,
    no_campaign_confirmed: bool = False,
    reason: str | None = None,
) -> Status:
    """Check transition prerequisites; evidence flags are from trusted service logic only.

    This domain helper is not exposed as an HTTP operation. Production also
    needs permissions, transaction guards, persisted evidence and audit.
    """
    if target not in _TRANSITIONS.get(current, ()):
        raise DomainError("invalid_transition", "Недопустимый переход статуса.")
    if target == Status.SUBMITTED and not payment_confirmed:
        raise DomainError("payment_unconfirmed", "Оплата не подтверждена.")
    if target == Status.APPROVED and not review_confirmed:
        raise DomainError("review_unconfirmed", "До согласования нужно завершить проверку.")
    if target == Status.ACTIVE and (not campaign_confirmed or cancellation_requested):
        raise DomainError("campaign_unconfirmed", "Нельзя подтвердить запуск кампании.")
    if target == Status.STOP_REQUESTED and (not cancellation_requested or not campaign_confirmed):
        raise DomainError("stop_unconfirmed", "Нужно подтвердить запрос остановки и кампанию.")
    if target == Status.RECONCILING and not campaign_confirmed:
        raise DomainError("campaign_unconfirmed", "До сверки нужно подтвердить кампанию.")
    if target in {Status.REJECTED, Status.CANCELED} and not (reason or "").strip():
        raise DomainError("reason_required", "Укажите причину.")
    if target == Status.CANCELED and current == Status.NEEDS_REVIEW and not no_campaign_confirmed:
        raise DomainError("campaign_may_exist", "Сначала проверьте, была ли создана кампания.")
    if current == Status.RECONCILING and target in {Status.COMPLETED, Status.CANCELED}:
        if not final_report_confirmed:
            raise DomainError("report_unconfirmed", "Финальный отчёт не подтверждён.")
        if target == Status.CANCELED and not cancellation_requested:
            raise DomainError("stop_unconfirmed", "Запрос остановки не подтверждён.")
    return target
