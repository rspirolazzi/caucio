"""The comparison has to notice what it looks for, or a load without problems proves nothing."""

from __future__ import annotations

from admin_api.scripts.channel_load import channel_state, compare, percentile


def real(
    order_id: str, status: str, channel: str = "rappi", events: tuple[str, ...] = (),
    delivery_by: str = "channel",
) -> dict:
    return {
        "order_id": order_id, "channel": channel, "status": status, "events": list(events),
        "delivery_by": delivery_by,
    }


def here(order_id: str, code: str, status: str | None = "confirmed", notified: bool = True) -> dict:
    action = {"status": status, "notified": notified} if status else None
    return {"reference": order_id, "status": {"code": code}, "channel_action": action}


def done(order_id: str, status_code: int = 200) -> dict:
    return {"order_id": order_id, "action": "take", "status_code": status_code}


def test_both_agree() -> None:
    orders = [
        real("1", "TAKEN"), real("2", "RECEIVED", "pedidosya"), real("3", "CANCELLED"),
        real("4", "READY_FOR_PICKUP", events=("hand_to_domiciliary", "ready_for_pick_up")),
        real("of another load", "SENT"),
    ]
    known = [
        here("1", "IN_PREPARATION"), here("2", "IN_PREPARATION", notified=False),
        here("3", "CANCELLED", None), here("4", "IN_TRANSIT"),
    ]
    # The failed attempts were not applied.
    received = [done("1", 500), done("1"), done("4")]
    assert not any(compare({"1", "2", "3", "4"}, orders, known, received).values())


def test_each_problem() -> None:
    orders = [real(str(n), "TAKEN") for n in range(1, 7)]
    known = [
        here("2", "IN_PREPARATION"), here("2", "IN_PREPARATION"), here("3", "CREATED", None),
        here("4", "IN_PREPARATION", "pending"), here("5", "IN_PREPARATION", "failed"),
        here("6", "IN_PREPARATION"),
    ]
    assert compare({str(n) for n in range(1, 7)}, orders, known, [done("6"), done("6")]) == {
        "missing": ["1"], "repeated": ["2"], "different": ["3", "4", "5"], "done_twice": ["6"],
    }


def test_the_channel_has_no_notice_of_ready_if_the_merchant_delivers() -> None:
    known = [here("1", "READY")]
    for delivery_by, different in (("merchant", []), ("channel", ["1"])):
        orders = [real("1", "ACCEPTED", "pedidosya", delivery_by=delivery_by)]
        assert compare({"1"}, orders, known, [])["different"] == different


def test_the_states_and_the_percentile() -> None:
    assert channel_state(real("1", "TAKEN", events=("close_order", "hand_to_domiciliary"))) == "DELIVERED"
    assert channel_state(real("1", "TIMEOUT")) == "FAILED"
    values = [float(n) for n in range(1, 101)]
    assert [percentile(values, share) for share in (0.5, 0.95, 1)] == [50, 95, 100]
    assert percentile([], 0.95) == 0
