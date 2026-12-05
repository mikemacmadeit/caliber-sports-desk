from copy import deepcopy
from spe.publishing.bookmark_identity import selection_key, legacy_home_key, legacy_home_ids, bookmark_fields
from spe.publishing.desk import build
from spe.desk.best_bets import _price_card
from spe.models.player_td.presentation import card_payload
from test_publication_pipeline import NOW, row


def test_home_and_research_share_canonical_identity_without_changing_source():
    original = row(market_id="receptions", side="over", line=3.5, pick="Over 3.5 receptions")
    before = deepcopy(original)
    home = _price_card(original)
    research = build([original], now=NOW)["rows"][0]
    assert home["selection_id"] == research["id"] == selection_key(original)
    assert original == before
    assert home["book_price"] == original["book_price"]


def test_td_response_gets_research_id_without_rewriting_frozen_payload():
    original = {"game_id": "g", "player_id": "p", "player_name": "Runner", "book_price": 160}
    payload = {"rows": [original]}
    before = deepcopy(payload)
    presented = card_payload(payload)["rows"][0]
    assert presented["selection_id"] == selection_key({**original, "market_id": "anytime_td", "side": "yes", "line": None})
    assert presented["book_price"] == 160
    assert payload == before
    assert bookmark_fields({"game_id": "g", "player_name": "Runner"}, touchdown=True) == {}


def test_legacy_home_hash_matches_javascript_and_filters_research():
    assert legacy_home_key("g|anytime_td|Player") == "54649f234e2a303b1a4eaf18"
    original = row(market_id="anytime_td", side="yes", line=None, player_name="Player")
    legacy = legacy_home_ids(original)[0]
    selected = build([original], now=NOW, saved={legacy})
    assert selected["total"] == 1
    assert selected["rows"][0]["legacy_selection_ids"] == [legacy]
    assert selected["rows"][0]["id"] == selection_key(original)
    assert build([original], now=NOW, saved=set())["total"] == 0


def test_legacy_aliases_do_not_guess_between_same_name_players_or_lines():
    one = row(market_id="receptions", side="over", line=3.5, pick="Over 3.5 receptions", player_name="Same Name", player_id="one")
    two = {**one, "player_id": "two"}
    legacy = legacy_home_ids(one)[0]
    assert build([one, two], now=NOW, saved={legacy})["total"] == 0
    exact = build([one, two], now=NOW, saved={selection_key(one)})
    assert exact["total"] == 1
    assert exact["rows"][0]["legacy_selection_ids"] == []
    changed = {**one, "line": 4.5, "pick": "Over 4.5 receptions"}
    assert build([changed], now=NOW, saved={legacy})["total"] == 0


def test_td_response_does_not_alias_ambiguous_legacy_player_names():
    payload = {"rows": [{"game_id": "g", "player_id": player, "player_name": "Same Name"} for player in ("one", "two")]}
    presented = card_payload(payload)
    assert all(row["legacy_selection_ids"] == [] for row in presented["rows"])
    assert len({row["selection_id"] for row in presented["rows"]}) == 2
