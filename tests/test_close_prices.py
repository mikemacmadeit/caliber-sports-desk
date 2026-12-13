import pytest

from spe.publishing import ledger


def selection(**changes):
    return {
        "pick_id": "priced",
        "game_id": "espn:fbs:1",
        "market_id": "moneyline",
        "sentence": "Already priced to win",
        "result": "win",
        "book_price": -150,
        "units": 100 / 150,
        "detail": "Actual 7",
        **changes,
    }


def test_saved_close_fills_a_blank_moneyline_and_leaves_a_posted_price():
    ledger._CLOSE_PRICES = {"blank": {"book_price": -200, "side": "home", "price_source": "espn_close"}}
    try:
        rows = ledger._recover_missing_prices([
            selection(),
            selection(pick_id="blank", book_price=None, units=None, sentence="Utah to win", detail="Actual 14"),
            selection(pick_id="unknown", book_price=None, units=None, sentence="Open to win"),
        ])
    finally:
        ledger._CLOSE_PRICES = None
    assert rows[0]["book_price"] == -150
    assert rows[1]["book_price"] == -200
    assert rows[1]["units"] == pytest.approx(0.5)
    assert rows[1]["price_source"] == "espn_close"
    assert "-200" in rows[1]["detail"]
    assert rows[2]["units"] is None


def test_shipped_close_prices_grade_toledo_at_minus_850():
    rows = ledger._recover_missing_prices([{
        "pick_id": "espn:fbs:401866468:saved:moneyline",
        "market_id": "moneyline",
        "sentence": "Toledo to win",
        "result": "win",
        "book_price": None,
        "units": None,
        "detail": "Actual 19",
    }])
    assert rows[0]["book_price"] == -850
    assert rows[0]["units"] == pytest.approx(100 / 850)
