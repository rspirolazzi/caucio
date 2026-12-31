"""What the clients of the channels have in common.

Nothing here logs or puts in an error what was sent or received: it can carry credentials,
tokens or data of a buyer.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import httpx

from admin_api.services.ingestion.channel_profiles import ChannelSourceProfile

ActionKind = Literal["accept", "reject", "cancel", "ready", "dispatched"]
DeliveryBy = Literal["channel", "merchant", "customer"]

# Canonical states in the order in which an order goes through them.
_PROGRESS = ("CREATED", "IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED")
# From which state each action is already done.
_DONE_FROM = {"accept": "IN_PREPARATION", "ready": "READY", "dispatched": "IN_TRANSIT"}
# From which state it is too late for them.
_LATE_FROM = {"reject": "IN_PREPARATION", "cancel": "IN_TRANSIT"}

CALL_TIMEOUT_SECONDS = 4.0
# The token is renewed a little before, so that it does not expire on the way.
TOKEN_MARGIN_SECONDS = 60
DEFAULT_RETRY_SECONDS = 30


class ChannelError(Exception):
    code = "CHANNEL_ERROR"

    def __init__(self, message: str = "") -> None:
        super().__init__(message or self.code)


class ChannelUnavailable(ChannelError):
    """Nobody knows if the channel applied what it was asked. Ask for the order before repeating."""

    code = "CHANNEL_UNAVAILABLE"


class ChannelRateLimited(ChannelError):
    code = "CHANNEL_RATE_LIMITED"

    def __init__(self, retry_after: int) -> None:
        super().__init__()
        self.retry_after = max(1, retry_after)


class ChannelCredentialsRejected(ChannelError):
    code = "CHANNEL_CREDENTIALS_REJECTED"


class ChannelOrderNotFound(ChannelError):
    code = "CHANNEL_ORDER_NOT_FOUND"


class ChannelStoreNotFound(ChannelError):
    """The credentials are good, but not for this store."""

    code = "CHANNEL_STORE_NOT_FOUND"


class ChannelActionNotAllowed(ChannelError):
    """The channel has no way to do it, for example cancel in Rappi after accepting."""

    code = "CHANNEL_ACTION_NOT_ALLOWED"


@dataclass(frozen=True, repr=False)
class Credentials:
    """Without a representation, so that it cannot end up in a log."""

    client_id: str
    client_secret: str


@dataclass(frozen=True)
class ChannelAction:
    kind: ActionKind
    order_id: str
    delivery_by: DeliveryBy
    # Over 1 if a previous answer was lost.
    attempt: int = 1
    minutes: int | None = None
    reason: str | None = None
    item_ids: tuple[str, ...] = ()
    # As the channel sent them. Only PedidosYa asks for them.
    items: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class ActionResult:
    confirmed: bool
    # False if the channel has no such action, so it knows nothing about it.
    notified: bool = True
    # State of the order in the words of the channel, when it is known.
    raw_status: str | None = None
    error_code: str | None = None


NOT_NOTIFIED = ActionResult(confirmed=True, notified=False)


class TokenCache:
    """Tokens in the memory of this process, for every client that it creates."""

    def __init__(self) -> None:
        self._tokens: dict[str, tuple[str, float]] = {}

    @staticmethod
    def key(url: str, credentials: Credentials) -> str:
        text = "\n".join((url, credentials.client_id, credentials.client_secret))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def get(self, key: str) -> str | None:
        token, expires_at = self._tokens.get(key, ("", 0.0))
        return token if time.monotonic() < expires_at else None

    def put(self, key: str, token: str, expires_in: float) -> None:
        now = time.monotonic()
        # Those of the credentials that nobody uses any more.
        self._tokens = {name: value for name, value in self._tokens.items() if value[1] > now}
        self._tokens[key] = (token, now + max(0.0, expires_in - TOKEN_MARGIN_SECONDS))

    def forget(self, key: str, token: str) -> None:
        """Only if it is still that one: another request can have renewed it."""
        if self._tokens.get(key, ("", 0.0))[0] == token:
            del self._tokens[key]


def _retry_after(response: httpx.Response) -> int:
    value = response.headers.get("Retry-After", "")
    return int(value) if value.isdecimal() else DEFAULT_RETRY_SECONDS


class ChannelClient(ABC):
    profile: ChannelSourceProfile
    token_url: str
    base_url: str

    def __init__(self, credentials: Credentials, tokens: TokenCache) -> None:
        self._credentials = credentials
        self._tokens = tokens
        # Whether the channel accepted the credentials in the last call.
        self.accepted = False

    @abstractmethod
    def _token_request(self) -> dict[str, Any]:
        """Arguments of the request for a token."""

    @abstractmethod
    def _token_header(self, token: str) -> dict[str, str]: ...

    @abstractmethod
    async def _supports(self, action: ChannelAction) -> bool:
        """Whether the channel has this action for the orders that are delivered in this way."""

    @abstractmethod
    async def _apply(self, action: ChannelAction) -> httpx.Response: ...

    @abstractmethod
    async def _state(self, order_id: str) -> str | None:
        """As `get_status`, without the queries that have to wait for others. None if unknown."""

    def _after_refusal(self, action: ChannelAction, raw_status: str | None) -> ActionResult:
        """The channel refused, and the state of the order does not explain it."""
        return ActionResult(False, True, raw_status, "CHANNEL_REFUSED")

    async def send(self, action: ChannelAction) -> ActionResult:
        """Tell the channel what the merchant decided.

        Raises when the result is unknown or can change by itself, so it has to be repeated.
        """
        if not await self._supports(action):
            return NOT_NOTIFIED
        try:
            # No channel has idempotency keys: the lost answer could have been a yes.
            if action.attempt > 1 and (
                known := self._judge(action, await self._state(action.order_id))
            ):
                return known
            response = await self._apply(action)
            if response.is_success:
                return ActionResult(True)
            raw_status = await self._state(action.order_id)
        except ChannelOrderNotFound as exc:
            return ActionResult(False, error_code=exc.code)
        return self._judge(action, raw_status) or self._after_refusal(action, raw_status)

    def _judge(self, action: ChannelAction, raw_status: str | None) -> ActionResult | None:
        """What this state says about the action. None if it can still be done."""
        status = self.profile.status_map.get(raw_status or "")
        if status is None:
            return None
        if status not in _PROGRESS:
            confirmed = status == "CANCELLED" and action.kind in _LATE_FROM
        elif action.kind in _DONE_FROM:
            if _PROGRESS.index(status) < _PROGRESS.index(_DONE_FROM[action.kind]):
                return None
            confirmed = True
        else:
            if _PROGRESS.index(status) < _PROGRESS.index(_LATE_FROM[action.kind]):
                return None
            confirmed = False
        return ActionResult(
            confirmed, True, raw_status, None if confirmed else "CHANNEL_ORDER_CHANGED"
        )

    @abstractmethod
    async def get_status(self, order_id: str) -> str:
        """State of the order in the words of the channel."""

    @abstractmethod
    async def list_orders(self, since: datetime, until: datetime) -> list[dict[str, Any]]:
        """The orders that the channel still tells about, as in its notices."""

    @abstractmethod
    async def order_history(self, order_id: str) -> list[dict[str, Any]]:
        """What the notices of this order said, or should have said, from the oldest one."""

    @abstractmethod
    async def check_store(self) -> bool:
        """Whether the credentials reach the store. Raises if they are not accepted."""

    async def register(self, address: str, secrets: dict[str, str]) -> None:  # noqa: B027
        """Ask the channel to send its notices here. It fills the secret of each event as it goes.

        Repeating it is safe. By default, the operator does it in the portal of the channel.
        """

    async def unregister(self) -> None:  # noqa: B027
        """Nothing is sent any more. Repeating it is safe."""

    async def _fetch(self, method: str, url: str, **options: Any) -> httpx.Response:
        try:
            # The timeout of httpx is for each part of the request, not for all of it.
            async with asyncio.timeout(CALL_TIMEOUT_SECONDS), httpx.AsyncClient() as client:
                response = await client.request(method, url, **options)
        except (httpx.HTTPError, TimeoutError):
            raise ChannelUnavailable("The channel did not answer") from None
        if response.status_code == 429:
            raise ChannelRateLimited(_retry_after(response))
        if response.status_code >= 500:
            raise ChannelUnavailable(f"The channel answered HTTP {response.status_code}")
        return response

    async def _token(self, key: str) -> str:
        if token := self._tokens.get(key):
            return token
        response = await self._fetch("POST", self.token_url, **self._token_request())
        if response.status_code in (400, 401, 403):
            raise ChannelCredentialsRejected()
        data = self._json(response)
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise ChannelUnavailable("The channel did not return a token")
        expires_in = data.get("expires_in")
        self._tokens.put(key, token, expires_in if isinstance(expires_in, int | float) else 0)
        return token

    async def _call(self, method: str, path: str, **options: Any) -> httpx.Response:
        """The caller decides what every 4xx means, except for the credentials and the limits."""
        key = self._tokens.key(self.token_url, self._credentials)
        for _ in range(2):
            token = await self._token(key)
            response = await self._fetch(
                method, f"{self.base_url}{path}", headers=self._token_header(token), **options
            )
            if response.status_code not in (401, 403):
                self.accepted = True
                return response
            # It can have been revoked before its time.
            self._tokens.forget(key, token)
        self.accepted = False
        raise ChannelCredentialsRejected()

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        if response.is_success:
            try:
                return response.json()
            except ValueError:
                pass
        raise ChannelUnavailable(f"Unexpected answer of the channel, HTTP {response.status_code}")
