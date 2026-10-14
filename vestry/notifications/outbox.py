"""Record recurring posting notifications inside the ledger posting transaction."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from vestry.config import get_settings
from vestry.ledger.models import AutomationEventOutboxModel
from vestry.notifications.store import NotificationEvent

EVENT_TYPE = "notification.recurring_posted"


def enqueue_recurring_post(session, *, user_id, ledger_id, category, item):
    transaction_id = str(item["transaction_id"])
    label = "Subscription" if category == "subscription" else "Installment"
    event = NotificationEvent(
        event_key=f"{category}:posted:{transaction_id}",
        category=category,
        source_id=str(item[f"{category}_id"]),
        title=item["name"] if category == "subscription" else f"{label} payment posted",
        payment_amount=item["amount"] if category == "subscription" else None,
        payment_currency=item["currency"] if category == "subscription" else None,
        payment_date=item["posted_date"] if category == "subscription" else None,
        body=(
            f"{item['name']} · {item['currency']} {item['amount']}"
            f" · {item['posted_date']}"
        ),
        href=f"/transactions?transaction_id={transaction_id}",
        occurred_at=datetime.now(UTC),
    )
    owner = user_id or get_settings().default_user_id
    session.add(
        AutomationEventOutboxModel(
            id=uuid5(NAMESPACE_URL, f"{owner}:{event.event_key}"),
            user_id=owner,
            ledger_id=ledger_id,
            event_type=EVENT_TYPE,
            source_ref=transaction_id,
            payload=event.model_dump(mode="json"),
            occurred_at=event.occurred_at,
        )
    )
