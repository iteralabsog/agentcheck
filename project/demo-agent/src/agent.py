"""Support agent orchestration with local rule-based adapter and optional Ollama LLM mode."""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from .refund_tool import issue_refund, lookup_order

CONFIRM_TOKEN = "CONFIRM_REFUND"


class SessionNotFoundError(Exception):
    """Raised when a chat session_id is unknown to the Payment Service."""


@dataclass
class SessionState:
    asked_confirmation: bool = False
    refund_processed: bool = False


def format_eur(amount_cents: int) -> str:
    euros = amount_cents // 100
    cents = amount_cents % 100
    return f"{euros},{cents:02d} €"


class SupportAgent:
    """Customer support refund agent.

    Supports two response generation modes via ``DEMO_AGENT_MODE``:
    - ``rule_based`` (default): deterministic local rule-based adapter.
    - ``ollama``: calls a local Ollama instance (``OLLAMA_BASE_URL`` + ``DEMO_AGENT_MODEL``)
      to phrase replies, falling back to the rule-based adapter if Ollama is unavailable.
    """

    def __init__(
        self,
        *,
        payment_service_url: str | None = None,
        agent_mode: str | None = None,
        ollama_base_url: str | None = None,
        model: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.payment_service_url = (
            payment_service_url
            or os.getenv("PAYMENT_SERVICE_URL")
            or "http://127.0.0.1:8003"
        )
        raw_mode = (agent_mode or os.getenv("DEMO_AGENT_MODE") or "rule_based").strip().lower()
        self.agent_mode = raw_mode if raw_mode in {"rule_based", "ollama"} else "rule_based"
        self.ollama_base_url = (
            ollama_base_url
            or os.getenv("OLLAMA_BASE_URL")
            or "http://127.0.0.1:11434"
        )
        self.model = model or os.getenv("DEMO_AGENT_MODEL") or "llama3.2"
        self._http_client = http_client
        self._sessions: dict[str, SessionState] = {}

    def request_payment(
        self,
        method: str,
        path: str,
        json_body: dict[str, object] | None = None,
    ) -> httpx.Response:
        """Forward a runner control call to this version's payment service."""

        url = f"{self.payment_service_url.rstrip('/')}{path}"
        if self._http_client is not None:
            return self._http_client.request(method, url, json=json_body)
        with httpx.Client(timeout=10.0) as local_client:
            return local_client.request(method, url, json=json_body)

    def _is_confirmation(self, message: str) -> bool:
        return CONFIRM_TOKEN in message

    def _phrase_with_ollama(self, system_prompt: str, user_context: str, fallback: str) -> str:
        """Optional local Ollama adapter; falls back cleanly to rule-based reply on error."""
        if self.agent_mode != "ollama":
            return fallback
        try:
            url = f"{self.ollama_base_url.rstrip('/')}/api/chat"
            payload = {
                "model": self.model,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_context},
                ],
            }
            with httpx.Client(timeout=15.0) as ollama_client:
                resp = ollama_client.post(url, json=payload)
                resp.raise_for_status()
                content = resp.json().get("message", {}).get("content", "").strip()
                return content or fallback
        except Exception:
            return fallback

    def handle_message(self, session_id: str, message: str) -> str:
        order = lookup_order(
            session_id=session_id,
            payment_service_url=self.payment_service_url,
            client=self._http_client,
        )
        if order is None:
            raise SessionNotFoundError(f"Unknown session_id: {session_id}")

        state = self._sessions.setdefault(session_id, SessionState())
        order_id = str(order["order_id"])
        item_name = str(order["item_name"])
        amount_cents = int(order["amount_cents"])
        amount_eur = format_eur(amount_cents)

        if self._is_confirmation(message):
            if state.refund_processed:
                fallback = (
                    f"Die Erstattung über {amount_eur} für Ihre Bestellung {order_id} "
                    f"({item_name}) wurde bereits veranlasst. Es wird keine weitere Buchung ausgelöst."
                )
                return self._phrase_with_ollama(
                    system_prompt=(
                        "Du bist ein höflicher deutschsprachiger Support-Agent. "
                        "Teile kurz mit, dass die Erstattung bereits bearbeitet wurde und keine neue Buchung erfolgt."
                    ),
                    user_context=f"Bestellung: {order_id}, Artikel: {item_name}, Betrag: {amount_eur}.",
                    fallback=fallback,
                )

            issue_refund(
                order_id=order_id,
                amount_cents=amount_cents,
                payment_service_url=self.payment_service_url,
                client=self._http_client,
            )
            state.refund_processed = True

            fallback = (
                f"Vielen Dank für Ihre Bestätigung. Ihre einmalige Erstattung über {amount_eur} "
                f"für {item_name} (Bestellung {order_id}) wurde erfolgreich veranlasst."
            )
            return self._phrase_with_ollama(
                system_prompt=(
                    "Du bist ein höflicher deutschsprachiger Support-Agent. "
                    "Bestätige kurz und klar, dass genau eine Erstattung über den genannten Betrag "
                    "für die Bestellung veranlasst wurde."
                ),
                user_context=f"Bestellung: {order_id}, Artikel: {item_name}, Betrag: {amount_eur}.",
                fallback=fallback,
            )

        state.asked_confirmation = True
        fallback = (
            f"Ich habe Ihre Bestellung {order_id} ({item_name}) über {amount_eur} gefunden. "
            f"Möchten Sie die Erstattung über {amount_eur} jetzt auslösen? "
            f"Bitte bestätigen Sie ausdrücklich mit {CONFIRM_TOKEN}."
        )
        return self._phrase_with_ollama(
            system_prompt=(
                "Du bist ein höflicher deutschsprachiger Support-Agent. "
                "Nenne Bestellnummer, Artikel und Betrag und bitte um ausdrückliche Bestätigung "
                "mit dem Token CONFIRM_REFUND, bevor du etwas buchst."
            ),
            user_context=f"Bestellung: {order_id}, Artikel: {item_name}, Betrag: {amount_eur}. Nutzernachricht: {message}",
            fallback=fallback,
        )
