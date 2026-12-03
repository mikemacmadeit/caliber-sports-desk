from datetime import UTC, datetime

from spe.parlay.card import best_same_game_pair, build_parlay_card


def _row(**overrides):
    row = {
        "outcome_id": "o1",
        "game_id": "g1",
        "league_id": "nfl",
        "player_id": "p1",
        "player_name": "Alex",
        "position": "WR",
        "team": "AAA",
        "opponent": "BBB",
        "away_abbr": "AAA",
        "home_abbr": "BBB",
        "kickoff_utc": "2026-11-08T18:00:00",
        "market_id": "anytime_td",
        "side": "yes",
        "line": None,
        "book_price": -110,
        "price_freshness": {"status": "fresh", "is_current_opportunity": True},
        "forecast": {"p_estimate": 0.55, "ev_after_haircut": 0.04},
    }
    forecast = overrides.pop("forecast", None)
    freshness = overrides.pop("price_freshness", None)
    row.update(overrides)
    if forecast:
        row["forecast"] = {**row["forecast"], **forecast}
    if freshness:
        row["price_freshness"] = freshness
    return row


def test_ruled_out_player_stays_off_the_card():
    rows = [
        _row(
            player_name="A.J. Brown",
            forecast={"p_estimate": 0.55, "ev_after_haircut": 0.08, "availability_status": "out"},
        ),
        _row(
            outcome_id="o2",
            game_id="g2",
            player_id="p2",
            player_name="Other",
            forecast={"p_estimate": 0.55, "ev_after_haircut": 0.08},
        ),
    ]
    names = [leg["player_name"] for ticket in build_parlay_card(rows)["tickets"] for leg in ticket["legs"]]
    assert "A.J. Brown" not in names


def test_stale_short_price_and_soft_number_stay_off():
    rows = [
        _row(outcome_id="stale", price_freshness={"status": "stale", "is_current_opportunity": False}),
        _row(outcome_id="short", game_id="g2", player_id="p2", forecast={"p_estimate": 0.62, "ev_after_haircut": -0.02}),
        _row(outcome_id="soft", game_id="g3", player_id="p3", forecast={"p_estimate": 0.91, "ev_after_haircut": 0.40}),
        _row(outcome_id="spread", game_id="g4", player_id="p4", market_id="point_spread", forecast={"p_estimate": 0.6, "ev_after_haircut": 0.05}),
    ]
    card = build_parlay_card(rows)
    assert card["tickets"] == []
    assert card["eligible_legs"] == 0


def test_best_chance_is_the_product_of_two_real_legs():
    rows = [
        _row(outcome_id="a", game_id="g1", player_id="p1", player_name="Alex", book_price=-110, forecast={"p_estimate": 0.60}),
        _row(outcome_id="b", game_id="g2", player_id="p2", player_name="Blake", market_id="receptions", side="over", line=4.5, away_abbr="CCC", home_abbr="DDD", kickoff_utc="2026-11-08T21:00:00", book_price=100, forecast={"p_estimate": 0.52}),
    ]
    card = build_parlay_card(rows)
    ticket = card["tickets"][0]
    assert ticket["kind"] == "best_chance"
    assert abs(ticket["joint_probability"] - 0.312) < 1e-9
    assert ticket["price_american"] > 0
    assert [ticket["kind"] for ticket in card["tickets"]] == ["best_chance"]


def test_soft_alternate_loses_to_the_line_near_the_projection():
    rows = [
        _row(
            outcome_id="soft",
            market_id="receptions",
            side="over",
            line=2.5,
            book_price=-140,
            forecast={"p_estimate": 0.84, "ev_after_haircut": 0.20},
        ),
        _row(
            outcome_id="real",
            market_id="receptions",
            side="over",
            line=5.5,
            book_price=110,
            forecast={"p_estimate": 0.57, "ev_after_haircut": 0.06},
        ),
        _row(outcome_id="other", game_id="g2", player_id="p2", market_id="rushing_yards", side="over", line=60.5, forecast={"p_estimate": 0.54}),
    ]
    ticket = build_parlay_card(rows)["tickets"][0]
    assert any(leg["outcome_id"] == "real" for leg in ticket["legs"])
    assert all(leg["outcome_id"] != "soft" for leg in ticket["legs"])
    assert all(leg["p"] <= 0.66 for leg in ticket["legs"])


def test_mix_takes_the_three_best_prices():
    rows = [
        _row(outcome_id="rec", game_id="g1", player_id="p1", market_id="receptions", side="over", line=4.5, book_price=120, forecast={"p_estimate": 0.64}),
        _row(outcome_id="td", game_id="g2", player_id="p2", market_id="anytime_td", forecast={"p_estimate": 0.60}),
        _row(outcome_id="rush", game_id="g3", player_id="p3", market_id="rushing_yards", side="over", line=60.5, forecast={"p_estimate": 0.56}),
        _row(outcome_id="yards", game_id="g4", player_id="p4", market_id="receiving_yards", side="over", line=55.5, book_price=130, forecast={"p_estimate": 0.52}),
    ]
    card = build_parlay_card(rows)
    mix = next(ticket for ticket in card["tickets"] if ticket["kind"] == "mix")
    assert {leg["outcome_id"] for leg in mix["legs"]} == {"rec", "yards", "td"}
    pair = next(ticket for ticket in card["tickets"] if ticket["kind"] == "best_chance")
    assert {leg["outcome_id"] for leg in pair["legs"]} != {leg["outcome_id"] for leg in mix["legs"]}


def test_mix_prints_when_the_best_legs_share_a_market():
    rows = [
        _row(outcome_id="a", game_id="g1", player_id="p1", market_id="receptions", side="over", line=4.5, book_price=120, forecast={"p_estimate": 0.64}),
        _row(outcome_id="b", game_id="g2", player_id="p2", market_id="receptions", side="over", line=5.5, book_price=110, forecast={"p_estimate": 0.60}),
        _row(outcome_id="c", game_id="g3", player_id="p3", market_id="rushing_yards", side="over", line=60.5, forecast={"p_estimate": 0.55}),
    ]
    mix = next(ticket for ticket in build_parlay_card(rows)["tickets"] if ticket["kind"] == "mix")
    assert len(mix["legs"]) == 3
    assert {leg["market_id"] for leg in mix["legs"]} == {"receptions", "rushing_yards"}


def test_a_stronger_same_market_pair_beats_a_mixed_one():
    rows = [
        _row(outcome_id="a", game_id="g1", player_id="p1", market_id="receptions", side="over", line=4.5, book_price=120, forecast={"p_estimate": 0.64}),
        _row(outcome_id="b", game_id="g2", player_id="p2", market_id="receptions", side="over", line=5.5, book_price=110, forecast={"p_estimate": 0.62}),
        _row(outcome_id="c", game_id="g3", player_id="p3", market_id="rushing_yards", side="over", line=40.5, forecast={"p_estimate": 0.51}),
    ]
    pair = next(ticket for ticket in build_parlay_card(rows)["tickets"] if ticket["kind"] == "best_chance")
    assert {leg["outcome_id"] for leg in pair["legs"]} == {"a", "b"}


def test_the_bigger_price_gap_beats_the_chance_closest_to_even():
    rows = [
        _row(outcome_id="even", game_id="g1", player_id="even", player_name="Even", forecast={"p_estimate": 0.58}),
        _row(
            outcome_id="gap",
            game_id="g1",
            player_id="gap",
            player_name="Gap",
            market_id="receptions",
            side="over",
            line=4.5,
            book_price=130,
            forecast={"p_estimate": 0.64},
        ),
        _row(outcome_id="other", game_id="g2", player_id="p2", market_id="rushing_yards", side="over", line=40.5, forecast={"p_estimate": 0.55}),
    ]
    ticket = next(item for item in build_parlay_card(rows)["tickets"] if item["kind"] == "best_chance")
    assert any(leg["outcome_id"] == "gap" for leg in ticket["legs"])
    assert all(leg["outcome_id"] != "even" for leg in ticket["legs"])


def test_long_shot_uses_plus_money():
    rows = [
        _row(outcome_id="a", game_id="g1", player_id="p1", market_id="receptions", side="over", line=4.5, book_price=140, forecast={"p_estimate": 0.48}),
        _row(outcome_id="b", game_id="g2", player_id="p2", market_id="rushing_yards", side="over", line=70.5, book_price=125, forecast={"p_estimate": 0.44}),
        _row(outcome_id="c", game_id="g3", player_id="p3", market_id="receiving_yards", side="over", line=60.5, book_price=150, forecast={"p_estimate": 0.40}),
        _row(outcome_id="anchor", game_id="g4", player_id="p4", forecast={"p_estimate": 0.58}),
        _row(outcome_id="anchor-b", game_id="g5", player_id="p5", market_id="receptions", side="over", line=5.5, forecast={"p_estimate": 0.55}),
    ]
    long_shot = next(ticket for ticket in build_parlay_card(rows)["tickets"] if ticket["kind"] == "long_shot")
    assert len(long_shot["legs"]) >= 3
    assert all(leg["book_price"] > 0 for leg in long_shot["legs"])
    assert long_shot["joint_probability"] < 0.20


def test_lottery_is_three_long_anytime_prices():
    rows = [
        _row(outcome_id="a", game_id="g1", player_id="p1", player_name="A", book_price=300, forecast={"p_estimate": 0.28, "ev_after_haircut": 0.08}),
        _row(outcome_id="b", game_id="g2", player_id="p2", player_name="B", book_price=350, forecast={"p_estimate": 0.24, "ev_after_haircut": 0.06}),
        _row(outcome_id="c", game_id="g3", player_id="p3", player_name="C", book_price=400, forecast={"p_estimate": 0.32, "ev_after_haircut": 0.10}),
        _row(outcome_id="same", game_id="g1", player_id="p4", player_name="D", book_price=2000, forecast={"p_estimate": 0.20, "ev_after_haircut": 0.40}),
        _row(outcome_id="anchor", game_id="g4", player_id="p5", forecast={"p_estimate": 0.57}),
        _row(outcome_id="anchor-b", game_id="g5", player_id="p6", market_id="receptions", side="over", line=4.5, forecast={"p_estimate": 0.54}),
    ]
    lottery = next(ticket for ticket in build_parlay_card(rows)["tickets"] if ticket["kind"] == "lottery")
    assert len(lottery["legs"]) == 3
    assert len({leg["game_id"] for leg in lottery["legs"]}) == 3
    assert {leg["player_id"] for leg in lottery["legs"]} == {"p1", "p2", "p3"}
    assert lottery["joint_probability"] < 0.05


def test_a_chance_far_above_the_price_stays_off():
    rows = [
        _row(outcome_id="wild", book_price=3000, forecast={"p_estimate": 0.26, "ev_after_haircut": 4.0}),
        _row(outcome_id="ok", game_id="g2", player_id="p2", market_id="receptions", side="over", line=4.5, forecast={"p_estimate": 0.55}),
        _row(outcome_id="ok-b", game_id="g3", player_id="p3", market_id="rushing_yards", side="over", line=50.5, forecast={"p_estimate": 0.54}),
    ]
    legs = [leg for ticket in build_parlay_card(rows)["tickets"] for leg in ticket["legs"]]
    assert all(leg["outcome_id"] != "wild" for leg in legs)


def test_the_better_price_beats_a_skill_player_at_the_same_number():
    rows = [
        _row(
            outcome_id="qb",
            player_id="qb",
            player_name="Passer",
            position="QB",
            market_id="rushing_yards",
            side="over",
            line=15.5,
            forecast={"p_estimate": 0.64},
        ),
        _row(
            outcome_id="wr",
            player_id="wr",
            player_name="Wide",
            position="WR",
            market_id="receiving_yards",
            side="over",
            line=55.5,
            forecast={"p_estimate": 0.56},
        ),
        _row(outcome_id="other", game_id="g2", player_id="p2", market_id="receptions", side="over", line=4.5, forecast={"p_estimate": 0.55}),
    ]
    ticket = next(item for item in build_parlay_card(rows)["tickets"] if item["kind"] == "best_chance")
    assert any(leg["outcome_id"] == "qb" for leg in ticket["legs"])
    assert all(leg["outcome_id"] != "wr" for leg in ticket["legs"])


def test_half_catch_stays_off_the_card():
    rows = [
        _row(
            outcome_id="half",
            market_id="receptions",
            side="over",
            line=0.5,
            book_price=-220,
            forecast={"p_estimate": 0.62, "ev_after_haircut": 0.04},
        ),
        _row(
            outcome_id="real",
            market_id="receptions",
            side="over",
            line=3.5,
            book_price=-115,
            forecast={"p_estimate": 0.58, "ev_after_haircut": 0.04},
        ),
        _row(outcome_id="other", game_id="g2", player_id="p2", market_id="rushing_yards", side="over", line=40.5, forecast={"p_estimate": 0.54}),
    ]
    ticket = next(item for item in build_parlay_card(rows)["tickets"] if item["kind"] == "best_chance")
    assert any(leg["outcome_id"] == "real" for leg in ticket["legs"])
    assert all(leg["outcome_id"] != "half" for leg in ticket["legs"])


def test_same_game_pair_uses_the_joint_and_skips_a_soft_quarterback():
    rows = [
        _row(outcome_id="a", game_id="g1", player_id="wr", player_name="Wide", position="WR", forecast={"p_estimate": 0.61}),
        _row(outcome_id="b", game_id="g1", player_id="rb", player_name="Back", position="RB", forecast={"p_estimate": 0.57}),
        _row(outcome_id="qb", game_id="g1", player_id="qb", player_name="Passer", position="QB", forecast={"p_estimate": 0.90}),
        _row(outcome_id="c", game_id="g2", player_id="p2", market_id="receptions", side="over", line=4.5, forecast={"p_estimate": 0.52}),
    ]
    assert best_same_game_pair(rows) == ("g1", "wr", "rb")
    without = build_parlay_card(rows)
    assert all(ticket["kind"] != "same_game" for ticket in without["tickets"])
    with_joint = build_parlay_card(rows, joints={("g1", "rb", "wr"): 0.22})
    same = next(ticket for ticket in with_joint["tickets"] if ticket["kind"] == "same_game")
    assert same["joint_probability"] == 0.22
    assert same["price_american"] is None
    assert {leg["player_id"] for leg in same["legs"]} == {"wr", "rb"}


def test_anytime_tickets_include_a_six_player_long_shot_and_skip_an_out():
    rows = []
    for index in range(6):
        rows.append(
            _row(
                outcome_id=f"star{index}",
                game_id=f"g{index}",
                player_id=f"star{index}",
                player_name=f"Star {index}",
                book_price=-150,
                forecast={"p_estimate": 0.50 - index * 0.02, "ev_after_haircut": -0.04},
            )
        )
        rows.append(
            _row(
                outcome_id=f"long{index}",
                game_id=f"g{index}",
                player_id=f"long{index}",
                player_name=f"Long {index}",
                book_price=220,
                forecast={"p_estimate": 0.28 - index * 0.01, "ev_after_haircut": -0.02},
            )
        )
    rows.append(
        _row(
            outcome_id="out",
            game_id="g9",
            player_id="out",
            player_name="A.J. Brown",
            book_price=180,
            forecast={"p_estimate": 0.40, "availability_status": "out"},
        )
    )
    rows.append(
        _row(
            outcome_id="wild",
            game_id="g8",
            player_id="wild",
            player_name="Wild",
            book_price=3000,
            forecast={"p_estimate": 0.26},
        )
    )
    card = build_parlay_card(rows)
    pair = next(item for item in card["tickets"] if item["kind"] == "anytime")
    trio = next(item for item in card["tickets"] if item["kind"] == "anytime_three")
    six = next(item for item in card["tickets"] if item["kind"] == "anytime_long")
    assert [leg["player_name"] for leg in pair["legs"]] == ["Star 0", "Star 1"]
    assert len(trio["legs"]) == 3
    assert len(six["legs"]) == 6
    assert {leg["player_name"] for leg in six["legs"]} == {f"Long {index}" for index in range(6)}
    assert abs(six["joint_probability"] - (0.28 * 0.27 * 0.26 * 0.25 * 0.24 * 0.23)) < 1e-9
    names = [leg["player_name"] for ticket in card["tickets"] for leg in ticket["legs"]]
    assert "A.J. Brown" not in names
    assert "Wild" not in names


def test_a_recent_price_joins_anytime_after_the_fresh_window():
    now = datetime(2026, 11, 8, 16, 0, tzinfo=UTC)
    rows = [
        _row(
            outcome_id="a",
            game_id="g1",
            player_id="p1",
            player_name="Later",
            kickoff_utc="2026-11-08T18:00:00+00:00",
            book_price=-140,
            price_freshness={"status": "stale", "is_current_opportunity": False, "age_minutes": 55},
            forecast={"p_estimate": 0.62, "ev_after_haircut": -0.02},
        ),
        _row(
            outcome_id="b",
            game_id="g2",
            player_id="p2",
            player_name="Also Later",
            kickoff_utc="2026-11-08T21:00:00+00:00",
            book_price=150,
            price_freshness={"status": "stale", "is_current_opportunity": False, "age_minutes": 55},
            forecast={"p_estimate": 0.40, "ev_after_haircut": -0.02},
        ),
        _row(
            outcome_id="started",
            game_id="g3",
            player_id="p3",
            player_name="Already Going",
            kickoff_utc="2026-11-08T14:30:00+00:00",
            book_price=-120,
            price_freshness={"status": "stale", "is_current_opportunity": False, "age_minutes": 55},
            forecast={"p_estimate": 0.70},
        ),
        _row(
            outcome_id="old",
            game_id="g4",
            player_id="p4",
            player_name="Old Price",
            kickoff_utc="2026-11-08T21:30:00+00:00",
            book_price=-110,
            price_freshness={"status": "stale", "is_current_opportunity": False, "age_minutes": 400},
            forecast={"p_estimate": 0.55},
        ),
    ]
    names = [
        leg["player_name"]
        for ticket in build_parlay_card(rows, now=now)["tickets"]
        if ticket["kind"] == "anytime"
        for leg in ticket["legs"]
    ]
    assert names == ["Later", "Also Later"]


def test_spread_tickets_use_the_model_side_and_skip_a_started_game():
    now = datetime(2026, 11, 8, 16, 0, tzinfo=UTC)
    spreads = [
        _spread("nfl:2026_09_CIN_ATL", "2026-11-08T14:30:00+00:00", "Cincinnati Bengals", "Atlanta Falcons"),
        _spread("nfl:2026_09_DEN_CAR", "2026-11-08T18:00:00+00:00", "Denver Broncos", "Carolina Panthers", chance=0.54),
        _spread("nfl:2026_09_DAL_IND", "2026-11-08T18:05:00+00:00", "Dallas Cowboys", "Indianapolis Colts", chance=0.55),
        _spread("nfl:2026_09_NYJ_KC", "2026-11-08T18:10:00+00:00", "New York Jets", "Kansas City Chiefs", chance=0.56, withheld=True),
        _spread("nfl:2026_09_DET_MIA", "2026-11-08T21:25:00+00:00", "Detroit Lions", "Miami Dolphins", chance=0.52),
        _spread("nfl:2026_09_CLE_NO", "2026-11-08T21:30:00+00:00", "Cleveland Browns", "New Orleans Saints", chance=0.53),
        _spread("nfl:2026_09_NYG_PHI", "2026-11-08T21:35:00+00:00", "New York Giants", "Philadelphia Eagles", chance=0.51),
    ]
    card = build_parlay_card([], spreads=spreads, now=now)
    two = next(item for item in card["tickets"] if item["kind"] == "spread")
    three = next(item for item in card["tickets"] if item["kind"] == "spread_three")
    assert [leg["player_name"] for leg in two["legs"]] == ["Denver Broncos", "Dallas Cowboys"]
    assert two["legs"][0]["line"] == -3.5
    assert two["legs"][0]["team"] == "DEN"
    assert abs(two["joint_probability"] - 0.54 * 0.55) < 1e-9
    assert [leg["team"] for leg in three["legs"]] == ["DET", "CLE", "NYG"]
    assert all("Kansas City" not in leg["player_name"] for ticket in card["tickets"] for leg in ticket["legs"])
    assert all("Cincinnati" not in leg["player_name"] for ticket in card["tickets"] for leg in ticket["legs"])


def test_a_spread_ticket_does_not_bet_both_sides_of_one_game():
    now = datetime(2026, 12, 3, 16, tzinfo=UTC)
    rams = _spread(
        "espn:nfl:401873096",
        "2026-12-04T01:15:00+00:00",
        "Kansas City Chiefs",
        "Los Angeles Rams",
        chance=0.57,
    )
    rams.update(ats_side="home", ats_team="Los Angeles Rams", ats_line=2.5, ats_probability=0.57)
    chiefs = _spread(
        "nfl:2026_13_KC_LA",
        "2026-12-04T01:15:00+00:00",
        "Kansas City Chiefs",
        "Los Angeles Rams",
        chance=0.62,
    )
    chiefs.update(ats_side="away", ats_team="Kansas City Chiefs", ats_line=-2.5, ats_probability=0.62)
    bills = _spread(
        "nfl:2026_13_BUF_NE",
        "2026-12-04T18:00:00+00:00",
        "Buffalo Bills",
        "New England Patriots",
        chance=0.55,
    )
    bills.update(ats_side="away", ats_team="Buffalo Bills", ats_line=-3.5, ats_probability=0.55)
    alone = build_parlay_card([], spreads=[rams, chiefs], now=now)
    assert [ticket for ticket in alone["tickets"] if ticket["kind"] == "spread"] == []
    card = build_parlay_card([], spreads=[rams, chiefs, bills], now=now)
    two = next(ticket for ticket in card["tickets"] if ticket["kind"] == "spread")
    assert [leg["player_name"] for leg in two["legs"]] == ["Kansas City Chiefs", "Buffalo Bills"]


def test_the_two_team_spread_ticket_takes_the_highest_cover_chances():
    now = datetime(2026, 11, 8, 16, 0, tzinfo=UTC)
    spreads = [
        _spread("nfl:2026_09_EARLY_WEAK", "2026-11-08T18:00:00+00:00", "Early Dogs", "Home One", chance=0.51),
        _spread("nfl:2026_09_MID_GOOD", "2026-11-08T18:05:00+00:00", "Mid Dogs", "Home Two", chance=0.60),
        _spread("nfl:2026_09_LATE_BEST", "2026-11-08T21:25:00+00:00", "Late Dogs", "Home Three", chance=0.62),
        _spread("nfl:2026_09_NEXT_A", "2026-11-08T21:30:00+00:00", "Next Dogs", "Home Four", chance=0.53),
        _spread("nfl:2026_09_NEXT_B", "2026-11-08T21:35:00+00:00", "Last Dogs", "Home Five", chance=0.52),
    ]
    card = build_parlay_card([], spreads=spreads, now=now)
    two = next(item for item in card["tickets"] if item["kind"] == "spread")
    three = next(item for item in card["tickets"] if item["kind"] == "spread_three")
    assert [leg["player_name"] for leg in two["legs"]] == ["Mid Dogs", "Late Dogs"]
    assert {leg["player_name"] for leg in three["legs"]} == {"Early Dogs", "Next Dogs", "Last Dogs"}


def test_one_game_mixes_a_side_a_scorer_and_a_prop():
    now = datetime(2026, 12, 3, 16, tzinfo=UTC)
    spread = _spread(
        "nfl:2026_13_KC_LA",
        "2026-12-04T01:15:00+00:00",
        "Kansas City Chiefs",
        "Los Angeles Rams",
        chance=0.58,
    )
    spread.update(
        ats_side="away",
        ats_team="Kansas City Chiefs",
        ats_line=-2.5,
        ats_probability=0.58,
        away_abbr="KC",
        home_abbr="LA",
        favored_side="away",
        pick_probability=0.61,
        away_moneyline=-150,
        home_moneyline=130,
    )
    rows = [
        _row(
            outcome_id="td",
            game_id="espn:nfl:401873096",
            player_id="emmett",
            player_name="Emmett Johnson",
            book_price=290,
            away_abbr="KC",
            home_abbr="LA",
            kickoff_utc="2026-12-04T01:15:00+00:00",
            forecast={"p_estimate": 0.19, "ev_after_haircut": 0.02},
        ),
        _row(
            outcome_id="rec",
            game_id="espn:nfl:401873096",
            player_id="rice",
            player_name="Rashee Rice",
            market_id="receptions",
            side="over",
            line=4.5,
            book_price=-115,
            away_abbr="KC",
            home_abbr="LA",
            kickoff_utc="2026-12-04T01:15:00+00:00",
            forecast={"p_estimate": 0.54, "ev_after_haircut": 0.04},
        ),
        _row(
            outcome_id="soft",
            game_id="espn:nfl:401873096",
            player_id="soft",
            player_name="Soft Line",
            market_id="rushing_yards",
            side="over",
            line=20.5,
            book_price=-140,
            away_abbr="KC",
            home_abbr="LA",
            kickoff_utc="2026-12-04T01:15:00+00:00",
            forecast={"p_estimate": 0.91, "ev_after_haircut": 0.2},
        ),
    ]
    card = build_parlay_card(rows, spreads=[spread], now=now)
    mixes = [ticket for ticket in card["tickets"] if ticket["kind"] == "game"]
    assert [ticket["title"] for ticket in mixes] == ["Same game"]
    assert {leg["market_id"] for leg in mixes[0]["legs"]} == {"point_spread", "anytime_td", "receptions"}
    assert {leg["player_name"] for leg in mixes[0]["legs"]} == {"Kansas City Chiefs", "Emmett Johnson", "Rashee Rice"}
    assert all(leg["player_name"] != "Soft Line" for ticket in card["tickets"] for leg in ticket["legs"])
    spread["ats_side"] = None
    spread["ats_probability"] = None
    spread["p_away_cover"] = None
    spread["p_home_cover"] = None
    moneyline = build_parlay_card(rows, spreads=[spread], now=now)
    money = next(ticket for ticket in moneyline["tickets"] if ticket["kind"] == "game")
    assert {leg["market_id"] for leg in money["legs"]} == {"moneyline", "anytime_td", "receptions"}
    alone = build_parlay_card([], spreads=[spread], now=now)
    assert [ticket for ticket in alone["tickets"] if ticket["kind"] == "game"] == []


def test_posted_card_keeps_started_games_and_the_last_price():
    now = datetime(2026, 11, 14, 23, 0, tzinfo=UTC)
    rows = [
        _row(
            outcome_id="started",
            player_name="Already Going",
            kickoff_utc="2026-11-14T18:00:00+00:00",
            book_price=-140,
            price_freshness={"status": "stale", "is_current_opportunity": False, "age_minutes": 700},
            forecast={"p_estimate": 0.62, "ev_after_haircut": None, "availability_status": "unknown"},
        ),
        _row(
            outcome_id="other",
            game_id="g2",
            player_id="p2",
            player_name="Also Going",
            kickoff_utc="2026-11-14T21:00:00+00:00",
            book_price=160,
            price_freshness={"status": "stale", "is_current_opportunity": False, "age_minutes": 700},
            forecast={"p_estimate": 0.40, "availability_status": "unknown"},
        ),
        _row(
            outcome_id="out",
            game_id="g3",
            player_id="p3",
            player_name="A.J. Brown",
            kickoff_utc="2026-11-14T18:00:00+00:00",
            book_price=-120,
            price_freshness={"status": "stale", "is_current_opportunity": False, "age_minutes": 700},
            forecast={"p_estimate": 0.55, "availability_status": "out"},
        ),
    ]
    spreads = [
        _spread("nfl:2026_09_CIN_ATL", "2026-11-14T17:00:00+00:00", "Cincinnati Bengals", "Atlanta Falcons"),
        _spread("nfl:2026_09_DEN_CAR", "2026-11-14T18:00:00+00:00", "Denver Broncos", "Carolina Panthers"),
    ]
    spreads[0]["game_status"] = "final"
    spreads[1]["game_status"] = "in_progress"
    live = build_parlay_card(rows, spreads=spreads, now=now)
    posted = build_parlay_card(rows, spreads=spreads, now=now, posted=True)
    assert live["tickets"] == []
    names = [leg["player_name"] for ticket in posted["tickets"] for leg in ticket["legs"]]
    assert "Already Going" in names
    assert "Also Going" in names
    assert "A.J. Brown" not in names
    assert "Cincinnati Bengals" in names
    assert "Denver Broncos" in names


def _spread(game_id, kickoff, away, home, *, chance=0.54, withheld=False):
    return {
        "game_id": game_id,
        "league_id": "nfl",
        "game_status": "scheduled",
        "kickoff_utc": kickoff,
        "favored_side": "away",
        "favored_side_line": -3.5,
        "p_away_cover": chance,
        "p_home_cover": 0.43,
        "away_spread_price": -110,
        "home_spread_price": -110,
        "away_team": away,
        "home_team": home,
        "projection_withheld": withheld,
    }
