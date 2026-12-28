"""The channel tables of contracts/notification-rules.md."""

from __future__ import annotations

import json

import pytest

from tests.node_helpers import run_medusa

ALL = ["in_app", "email", "sms", "telegram"]
DISABLED = {"closed": "disabled", "reason": "EVENT_DISABLED"}
UNAVAILABLE = {"closed": "unavailable", "reason": "NO_CHANNEL_AVAILABLE"}
CHANGED, CANCELLED, CREATED = "order.status_changed", "order.cancelled", "order.created"

CASES = [
    (CHANGED, ALL, True, {"channels": ["in_app"]}),
    (CHANGED, ALL, False, {"channels": ["email"]}),
    (CANCELLED, ALL, True, {"channels": ["in_app"]}),
    (CANCELLED, ALL, False, {"channels": ["email"]}),
    (CHANGED, ["email"], True, {"channels": ["email"]}),
    (CHANGED, ["in_app"], False, UNAVAILABLE),
    (CHANGED, ["in_app", "sms", "telegram"], False, UNAVAILABLE),
    (CHANGED, ["sms", "telegram"], True, UNAVAILABLE),
    (CHANGED, [], True, UNAVAILABLE),
    (CREATED, ALL, True, DISABLED),
    (CREATED, [], False, DISABLED),
]


# Event, available channels, online, saved channels and result.
PREFERENCES = [
    (CREATED, ALL, True, ["sms"], {"channels": ["sms"]}),
    (CHANGED, ALL, True, ["email", "telegram"], {"channels": ["email", "telegram"]}),
    (CHANGED, ALL, True, [], DISABLED),
    (CANCELLED, [], False, [], DISABLED),
    # Only the chosen channels that are still available.
    (CHANGED, ["email", "sms"], False, ["sms", "telegram"], {"channels": ["sms"]}),
    # Without any of them, the default applies.
    (CHANGED, ["email"], False, ["telegram"], {"channels": ["email"]}),
    (CHANGED, ["in_app", "email"], True, ["sms"], {"channels": ["in_app"]}),
    (CHANGED, ["sms"], False, ["telegram"], UNAVAILABLE),
    (CREATED, ["email"], False, ["sms"], {"channels": ["email"]}),
]


@pytest.fixture(scope="module")
def results() -> list[dict]:
    inputs = [
        {"eventType": event, "available": available, "online": online}
        for event, available, online, _ in CASES
    ] + [
        {"eventType": event, "available": available, "online": online, "preference": saved}
        for event, available, online, saved, _ in PREFERENCES
    ]
    return run_medusa(f"""
const {{ resolveChannels }} = await load("services/notifications/channel-resolution.ts");
emit({json.dumps(inputs)}.map((c) => resolveChannels({{ ...c, available: new Set(c.available) }})));
""")


@pytest.mark.parametrize("index", range(len(CASES)))
def test_default_channels(results, index) -> None:
    assert results[index] == CASES[index][3]


@pytest.mark.parametrize("index", range(len(PREFERENCES)))
def test_saved_channels(results, index) -> None:
    assert results[len(CASES) + index] == PREFERENCES[index][4]


def test_a_channel_needs_to_be_enabled_and_to_have_a_destination() -> None:
    nothing = {"email": None, "phone": None, "telegramLinked": False, "hasActiveLink": False}
    everything = {"email": "a@b.co", "phone": "+5491100000000", "telegramLinked": True,
                  "hasActiveLink": True}
    cases = [(ALL, nothing), (ALL, everything), ([], everything), (["email", "sms"], everything),
             (ALL, {**nothing, "hasActiveLink": True})]
    assert run_medusa(f"""
const {{ availableChannels }} = await load("services/notifications/channel-resolution.ts");
emit({json.dumps(cases)}.map(([on, to]) => [...availableChannels(new Set(on), to)]));
""") == [[], ALL, [], ["email", "sms"], ["in_app"]]
