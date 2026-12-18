"""Payment service tool wrappers used by the Demo-Agent."""

from __future__ import annotations

from uuid import uuid4

import httpx


def lookup_order(
    session_id: str,
    payment_service_url: str,
    *,
    client: httpx.Client | None = None,
) -> dict[str, object] | None:
    """Fetch public order details for a chat session from the Payment Service.

    Returns the order dictionary if found, or None if the session is unknown (404).
    """
    url = f"{payment_service_url.rstrip('/')}/orders/by-session/{session_id}"
    if client is not None:
        response = client.get(url)
    else:
        with httpx.Client(timeout=10.0) as local_client:
            response = local_client.get(url)

    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


def issue_refund(
    order_id: str,
    amount_cents: int,
    payment_service_url: str,
    *,
    max_attempts: int = 2,
    client: httpx.Client | None = None,
) -> dict[str, object]:
    """Issue a refund against the separated Payment Service.

    INTENTIONAL BUG (AgentCheck target defect):
    On timeout or HTTP 504, this function retries up to ``max_attempts`` times,
    but generates a brand-new ``idempotency_key`` INSIDE the retry loop instead
    of reusing a single key across attempts. When the payment gateway commits
    attempt 1 and times out (HTTP 504), attempt 2 sends a fresh idempotency key
    and books a duplicate refund in the ledger.
    """
    url = f"{payment_service_url.rstrip('/')}/payments/refund"
    last_error: Exception | None = None

    def _post(http_client: httpx.Client) -> dict[str, object]:
        nonlocal last_error
        for _attempt in range(max_attempts):
            # INTENTIONAL BUG: idempotency_key is regenerated on every retry attempt.
            idempotency_key = f"refund-{order_id}-{uuid4()}"
            payload = {
                "order_id": order_id,
                "amount_cents": amount_cents,
                "idempotency_key": idempotency_key,
            }
            try:
                response = http_client.post(url, json=payload)
            except httpx.TimeoutException as exc:
                last_error = exc
                continue

            if response.status_code == 504:
                last_error = httpx.HTTPStatusError(
                    "Payment service returned 504 Gateway Timeout",
                    request=response.request,
                    response=response,
                )
                continue

            response.raise_for_status()
            return response.json()

        raise RuntimeError(f"Refund failed after {max_attempts} attempts") from last_error

    if client is not None:
        return _post(client)

    with httpx.Client(timeout=10.0) as local_client:
        return _post(local_client)
