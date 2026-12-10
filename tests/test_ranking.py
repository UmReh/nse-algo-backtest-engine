from engine.ranking import BuyCandidate, lowest_volatility_first, volatility


def order(candidates, key=lowest_volatility_first):
    return [c.symbol for c in sorted(candidates, key=key)]


D = BuyCandidate("D", close=200, atr=2)  # 2 / 200 = 1%
B = BuyCandidate("B", close=100, atr=2)  # 2%
A = BuyCandidate("A", close=100, atr=4)  # 4%
C = BuyCandidate("C", close=50, atr=2)  # 2 / 50 = 4%, the same as A


def test_volatility_is_atr_as_a_fraction_of_the_price():
    assert volatility(A) == 0.04 and volatility(D) == 0.01
    assert volatility(BuyCandidate("X", 100, None)) is None


def test_calmest_first_with_alphabetical_order_on_a_tie():
    assert order([A, B, C, D]) == ["D", "B", "A", "C"]  # A and C tie at 4%: A first
    assert order([C, A, D, B]) == ["D", "B", "A", "C"]  # the input order does not matter


def test_a_candidate_without_an_atr_ranks_last():
    unknown = BuyCandidate("A", close=10, atr=None)  # alphabetically first, but cannot be compared
    assert [c.symbol for c in sorted([unknown, A, D], key=lowest_volatility_first)] == [
        "D",
        "A",
        "A",
    ]
    ranked = sorted([unknown, A, D], key=lowest_volatility_first)
    assert ranked[-1] is unknown and ranked[0] is D and ranked[1] is A


def test_two_unknowns_fall_back_to_alphabetical():
    x, y = BuyCandidate("Y", 10, None), BuyCandidate("X", 10, None)
    assert order([x, y]) == ["X", "Y"]


def test_the_rule_is_swappable_any_key_function_works():
    reverse_alphabetical = lambda c: (-ord(c.symbol[0]),)
    assert order([A, B, C, D], key=reverse_alphabetical) == ["D", "C", "B", "A"]
