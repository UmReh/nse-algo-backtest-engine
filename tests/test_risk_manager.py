from datetime import date, timedelta

import pytest

from engine.events import FillEvent, MarketEvent, OrderEvent, Side, SignalEvent, SignalType
from engine.portfolio import Portfolio
from engine.risk.manager import ApprovedOrder, RiskManager

D = date(2024, 1, 1)


def pf(cash: float = 100_000, holding: int = 0) -> Portfolio:
    """Portfolio with price 50 and `holding` shares already bought at 50."""
    p = Portfolio(cash)
    p.on_bar(MarketEvent("X", D, 50, 50, 50, 50, 1))
    if holding:
        p.on_fill(FillEvent("X", D, Side.BUY, holding, 50, 0))
    return p


def buy(qty: int) -> OrderEvent:
    return OrderEvent("X", D, Side.BUY, qty)


def sell(qty: int) -> OrderEvent:
    return OrderEvent("X", D, Side.SELL, qty)


def qty_of(decision) -> int | None:
    return decision.approved.order.quantity if decision.approved else None


def test_normal_order_is_approved_unchanged():
    d = RiskManager().review(buy(100), 50, pf())  # 5,000 = 5% of equity
    assert qty_of(d) == 100 and d.reason.startswith("approved")


def test_oversized_order_is_resized_to_the_position_cap():
    d = RiskManager().review(buy(500), 50, pf())  # cap = 20% of 100,000 = 20,000 = 400 shares
    assert qty_of(d) == 400 and "max position size" in d.reason


def test_existing_position_counts_towards_the_cap():
    assert qty_of(RiskManager().review(buy(200), 50, pf(holding=300))) == 100  # 5,000 room left
    d = RiskManager().review(buy(10), 50, pf(holding=400))  # already at the cap
    assert d.approved is None and "max position size" in d.reason


def test_cash_limits_the_order_using_the_price_buffer():
    risk = RiskManager(max_position_pct=1.0, max_total_invested=None)
    assert qty_of(risk.review(buy(5000), 50, pf())) == 1960  # 100,000 // (50 * 1.02)
    # 1,999 shares held: cash left is 50 (can't afford 51), but the position cap still has room for 1
    d = risk.review(buy(1), 50, pf(holding=1999))
    assert d.approved is None and "available cash" in d.reason


def test_kill_switch_blocks_buys_but_allows_sells():
    risk, p = RiskManager(), pf(holding=10)
    risk.trip("manual test")
    d = risk.review(buy(1), 50, p)
    assert d.approved is None and "kill switch" in d.reason
    assert qty_of(risk.review(sell(10), 50, p)) == 10


def test_drawdown_trips_the_kill_switch_and_it_stays_tripped():
    risk = RiskManager()
    risk.check_equity(100)
    risk.check_equity(81)  # 19% down: fine
    assert not risk.killed
    risk.check_equity(79)  # over 20% down
    assert risk.killed
    risk.check_equity(200)  # recovery does not switch it back on
    assert risk.killed


def test_sell_without_position_rejected_and_oversized_sell_trimmed():
    risk = RiskManager()
    assert risk.review(sell(5), 50, pf()).approved is None
    assert qty_of(risk.review(sell(25), 50, pf(holding=10))) == 10


def test_approved_order_cannot_be_forged():
    with pytest.raises(ValueError):
        ApprovedOrder(buy(1), object())
    with pytest.raises(TypeError):
        ApprovedOrder(buy(1))


def test_every_decision_has_a_reason():
    risk = RiskManager()
    for order in [buy(100), buy(500), sell(5)]:
        assert risk.review(order, 50, pf()).reason


def test_bad_settings_rejected():
    for kw in [{"max_position_pct": 0}, {"max_drawdown": 1}, {"price_buffer": -1}]:
        with pytest.raises(ValueError):
            RiskManager(**kw)


def test_selling_with_nothing_held_says_so_in_plain_words():
    d = RiskManager().review(sell(5), 50, pf())
    assert d.approved is None and d.reason == "rejected: nothing to sell"


def test_reset_allows_buying_again_and_starts_a_fresh_drawdown_peak():
    risk = RiskManager()
    risk.check_equity(100)
    risk.check_equity(79)  # over 20% down: trips
    assert risk.review(buy(10), 50, pf()).approved is None
    risk.reset()
    assert not risk.killed and risk.kill_reason == ""
    assert qty_of(risk.review(buy(10), 50, pf())) == 10  # buying works again
    risk.check_equity(79)  # still low, but the old peak of 100 is forgotten: no instant re-trip
    assert not risk.killed
    risk.check_equity(60)  # more than 20% below the new peak of 79: trips again
    assert risk.killed


def test_manual_trip_can_be_reset():
    risk = RiskManager()
    risk.trip("manual")
    risk.reset()
    assert qty_of(risk.review(buy(10), 50, pf())) == 10


def test_resizing_keeps_the_planned_stop_price():
    order = OrderEvent("X", D, Side.BUY, 500, stop_price=45.0)
    d = RiskManager().review(order, 50, pf())  # cap is 400 shares
    assert qty_of(d) == 400 and d.approved.order.stop_price == 45.0


def test_risk_sized_order_is_capped_by_the_position_limit():
    p = Portfolio(100_000, sizing="risk")
    p.on_bar(MarketEvent("X", D, 1000, 1000, 1000, 1000, 1))
    order = p.order_from_signal(SignalEvent("X", D, SignalType.LONG), atr=20)
    # 2,000 at risk / stop distance 40 = 50 shares; stop = 1,000 - 40; but 50 x 1,000 = 50% of equity
    assert (order.quantity, order.stop_price) == (50, 960)
    d = RiskManager().review(order, 1000, p)
    assert qty_of(d) == 20 and "max position size" in d.reason  # 20% cap = 20,000 / 1,000
    assert d.approved.order.stop_price == 960


# ---------------------------------------------------------------- daily loss limit (Chunk 17)
def buy_on(day_offset: int, qty: int = 10) -> OrderEvent:
    return OrderEvent("X", D + timedelta(days=day_offset), Side.BUY, qty)


def test_daily_loss_limit_defaults_to_three_percent():
    assert RiskManager().daily_loss_limit == 0.03


def test_hit_blocks_buys_decided_that_day_with_the_numbers_in_the_reason():
    risk = RiskManager()
    risk.check_daily_loss(D, equity=96, day_start_equity=100)  # down 4%, limit 3%
    d = risk.review(buy_on(0), 50, pf())
    assert d.approved is None
    assert d.reason == "rejected: daily loss limit (down 4.00% today, limit 3%)"
    assert risk.daily_limit_days == [D] and risk.daily_limit_blocked == 1


def test_loss_must_be_more_than_the_limit_exactly_three_percent_is_fine():
    risk = RiskManager()
    risk.check_daily_loss(D, equity=97, day_start_equity=100)  # exactly 3.00% down
    assert risk.daily_limit_days == [] and qty_of(risk.review(buy_on(0), 50, pf())) == 10
    risk.check_daily_loss(D, equity=96.99, day_start_equity=100)  # 3.01% down
    assert risk.daily_limit_days == [D]


def test_sells_are_still_allowed_on_the_day_the_limit_is_hit():
    risk = RiskManager()
    risk.check_daily_loss(D, 96, 100)
    assert qty_of(risk.review(sell(10), 50, pf(holding=10))) == 10
    assert risk.daily_limit_blocked == 0  # only buys count as blocked


def test_the_limit_lifts_by_itself_the_next_day():
    risk = RiskManager()
    risk.check_daily_loss(D, 96, 100)
    assert risk.review(buy_on(0), 50, pf()).approved is None  # same day: blocked
    assert qty_of(risk.review(buy_on(1), 50, pf())) == 10  # next day: no reset call needed


def test_a_day_is_counted_once_even_if_checked_again():
    risk = RiskManager()
    risk.check_daily_loss(D, 96, 100)
    risk.check_daily_loss(D, 90, 100)  # worse, same day
    assert risk.daily_limit_days == [D]
    risk.check_daily_loss(D + timedelta(days=1), 90, 100)  # another bad day counts separately
    assert len(risk.daily_limit_days) == 2


def test_limit_can_be_turned_off_and_bad_values_are_rejected():
    off = RiskManager(daily_loss_limit=None)
    off.check_daily_loss(D, 50, 100)
    assert off.daily_limit_days == [] and qty_of(off.review(buy_on(0), 50, pf())) == 10
    for bad in (0, 1, -0.1):
        with pytest.raises(ValueError):
            RiskManager(daily_loss_limit=bad)


def test_daily_limit_and_kill_switch_do_not_interfere():
    risk = RiskManager()
    risk.check_daily_loss(D, 96, 100)
    assert not risk.killed  # a bad day is not an emergency
    risk.check_equity(100)
    risk.check_equity(79)  # the drawdown trips the kill switch, which is not a daily-limit hit
    assert risk.killed and risk.daily_limit_days == [D]


def test_kill_switch_reason_comes_first_and_its_reset_leaves_the_day_limit_alone():
    risk = RiskManager()
    risk.trip("manual")
    risk.check_daily_loss(D, 96, 100)
    assert risk.review(buy_on(0), 50, pf()).reason.startswith("kill switch on")
    assert risk.daily_limit_blocked == 0  # the kill switch answered first
    risk.reset()  # a person restarts trading, but the bad day is still bad
    assert risk.review(buy_on(0), 50, pf()).reason.startswith("rejected: daily loss limit")
    assert qty_of(risk.review(buy_on(1), 50, pf())) == 10  # and tomorrow is fine


def test_cash_check_uses_cash_not_already_reserved_for_other_pending_buys():
    p = pf()  # 100,000 cash, price 50
    p.reserve(
        "OTHER", 99_000
    )  # an approved buy in another symbol will take 99,000 at the next open
    d = RiskManager(max_position_pct=1.0, max_total_invested=None).review(buy(500), 50, p)
    assert qty_of(d) == 19 and "available cash" in d.reason  # 1,000 // (50 x 1.02)
    p.release("OTHER")
    assert (
        qty_of(RiskManager(max_position_pct=1.0, max_total_invested=None).review(buy(500), 50, p))
        == 500
    )


# ------------------------------------------------- portfolio-level caps (Chunk 19b)
def book(*holdings: tuple[str, int, float]) -> Portfolio:
    """100,000 cash, then buy each (symbol, shares, price) at that price with no costs."""
    p = Portfolio(100_000)
    for symbol, qty, price in holdings:
        p.on_bar(MarketEvent(symbol, D, price, price, price, price, 1))
        p.on_fill(FillEvent(symbol, D, Side.BUY, qty, price, 0))
    return p


def buy_of(symbol: str, qty: int = 10) -> OrderEvent:
    return OrderEvent(symbol, D, Side.BUY, qty)


def test_defaults_are_three_positions_and_sixty_percent_invested():
    r = RiskManager()
    assert (r.max_open_positions, r.max_total_invested) == (3, 0.60)


def test_a_new_symbol_is_rejected_when_the_position_cap_is_reached():
    p = book(("A", 10, 50), ("B", 10, 50), ("C", 10, 50))
    risk = RiskManager()
    d = risk.review(buy_of("D"), 50, p)
    assert d.approved is None and d.reason == "rejected: max open positions 3/3 (3 held, 0 pending)"
    assert risk.position_cap_blocked == 1


def test_pending_buys_count_towards_the_position_cap():
    p = book(("A", 10, 50))
    p.reserve("B", 500)
    p.reserve("C", 500)  # approved at the date's earlier reviews, not filled yet
    d = RiskManager().review(buy_of("D"), 50, p)
    assert d.reason == "rejected: max open positions 3/3 (1 held, 2 pending)"
    p.release("C")  # one slot free again: held 1 + pending 1 = 2 < 3
    assert qty_of(RiskManager().review(buy_of("D"), 50, p)) == 10


def test_position_cap_can_be_turned_off_and_bad_values_are_rejected():
    p = book(("A", 10, 50), ("B", 10, 50), ("C", 10, 50))
    assert qty_of(RiskManager(max_open_positions=None).review(buy_of("D"), 50, p)) == 10
    for bad in (0, -1):
        with pytest.raises(ValueError):
            RiskManager(max_open_positions=bad)
    for bad in (0, 1.5, -0.1):
        with pytest.raises(ValueError):
            RiskManager(max_total_invested=bad)


def test_sells_are_always_allowed_at_the_position_cap_and_over_the_invested_cap():
    p = book(("A", 100, 50), ("B", 100, 50), ("C", 100, 50))  # 3/3 positions, 15,000 invested
    risk = RiskManager(max_total_invested=0.05)  # far below the 15% already invested
    sell_order = OrderEvent("A", D, Side.SELL, 100)
    assert qty_of(risk.review(sell_order, 50, p)) == 100
    assert risk.position_cap_blocked == 0 and risk.invested_cap_limited == 0


def test_invested_cap_resizes_and_rejects_by_hand():
    risk = RiskManager(max_position_pct=1.0, max_open_positions=None, max_total_invested=0.30)
    p = book(("X", 400, 50))  # 20,000 invested of 100,000 equity
    d = risk.review(buy_of("Y", 500), 40, p)  # room = 30,000 - 20,000 = 10,000 -> 250 shares at 40
    assert qty_of(d) == 250 and d.reason == "resized 500 -> 250 (portfolio invested cap 30%)"
    p.reserve("Z", 4_000)  # a pending buy elsewhere counts as invested: room 6,000 -> 150
    assert qty_of(risk.review(buy_of("Y", 500), 40, p)) == 150
    p.reserve("Z", 10_000)  # now 30,000 is committed: no room at all
    d = risk.review(buy_of("Y", 500), 40, p)
    assert d.approved is None and d.reason == "rejected: no room (portfolio invested cap 30%)"
    assert risk.invested_cap_limited == 3


def test_invested_cap_sees_current_values_so_a_winner_that_grew_leaves_less_room():
    risk = RiskManager(max_position_pct=1.0, max_open_positions=None, max_total_invested=0.40)
    p = book(("X", 400, 50))  # bought at 20% of equity
    assert qty_of(risk.review(buy_of("Y", 1_000), 100, p)) == 200  # room 40,000 - 20,000 = 20,000
    p.mark(MarketEvent("X", D, 87.5, 87.5, 87.5, 87.5, 1))  # X now worth 35,000 of 115,000 equity
    assert qty_of(risk.review(buy_of("Y", 1_000), 100, p)) == 110  # room 46,000 - 35,000 = 11,000


def test_when_two_limits_tie_the_per_symbol_limit_is_named_first():
    risk = RiskManager(max_position_pct=0.30, max_open_positions=None, max_total_invested=0.30)
    d = risk.review(buy_of("Y", 1_000), 100, book())  # both allow 300 shares
    assert qty_of(d) == 300 and d.reason == "resized 1000 -> 300 (max position size)"
    assert risk.invested_cap_limited == 0
