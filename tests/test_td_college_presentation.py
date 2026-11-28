"""The real card/detail/receipt boundary must retain college research facts."""
from copy import deepcopy
from datetime import timedelta

import pytest

from spe.models.player_td.customer_explanation import build
from spe.models.player_td.presentation import card_payload
from spe.models.player_td.scoring_case import build as scoring_case
from spe.models.player_td.selection_evidence import build_evidence


def research_row():
    football = {'supported': True, 'source': 'Saved college box scores and play-by-play',
        'measured_games': 4, 'evidence_tier': 'historical_measured', 'missing': [],
        'cautions': ['Latest two-game goal-line share is unknown.'],
        'reasons': [
            {'kind': 'current_role', 'text': '17 carries per game over the latest two team games.',
             'source': 'Complete prior-game box scores', 'window': 'Latest two team games'},
            {'kind': 'historical_scoring_area', 'text': '1.3 carries inside the five per measured game.',
             'source': 'Stored college play-by-play', 'window': 'Four measured prior games'},
            {'kind': 'matchup_context', 'text': 'Opponent allowed 147 rushing yards per game to running backs.',
             'source': 'Stored prior-game boxes', 'window': 'Six prior games'}]}
    row = {'game_id': 'g', 'league_id': 'fbs', 'player_id': 'p', 'player_name': 'Research Player',
           'forecast': {'p_estimate': .52, 'data_cutoff': '2026-11-28T16:00:00Z'},
           'desk_analysis': {'features': {}, 'combination': {}}}
    evidence = build_evidence(row, football)
    selected = {'player_id': 'p', 'name': 'Research Player', 'probability': .52,
        'american': 150, 'break_even': .4, 'stress_low': None, 'stress_high': None,
        'conservative_expected_return': None, 'research_expected_return': .3,
        'research_basis': 'point_estimate', 'research_provisional': True, 'research_eligible': True,
        'evidence': evidence, 'football_case': football, 'bet_qualified': False,
        'qualification_blockers': ['College probability validation is incomplete.'],
        'main_risk': 'Current playing status is unconfirmed.', 'cautions': football['cautions']}
    row['decision'] = {'version': 'scoring_case_v7', 'selection_kind': 'research_candidate',
        'selected': selected, 'research_candidate': selected, 'recommended_bet': None,
        'most_likely': {'player_id': 'favorite', 'name': 'Favorite', 'probability': .70},
        'reason': 'Recorded scoring-area work and the saved price support a provisional research choice.',
        'comparison': {'name': 'Favorite', 'text': 'The favorite has the higher chance; the research candidate has the better saved price comparison.'}}
    return row


def test_college_facts_and_unknown_range_survive_customer_card_and_detail():
    row = research_row()
    before = deepcopy(row)
    customer = build(row)
    assert '17 carries' in customer['why'] and '1.3 carries' in customer['why']
    assert '147 rushing yards' in customer['matchup']
    assert 'point estimate' in customer['price'] and 'range is unavailable' in customer['price']
    assert customer['label'] == 'Provisional research pick'
    assert 'No approved bet' in customer['caution']
    public = card_payload({'rows': [row]})['rows'][0]['decision']
    assert public['selected']['evidence']['measured_games'] == 4
    assert public['selected']['stress_low'] is None
    assert public['most_likely']['player_id'] == 'favorite'
    assert public['recommended_bet'] is None
    detail = scoring_case(row)
    assert len(detail['support']) == 3 and detail['paths'] == []
    assert row == before


@pytest.mark.parametrize('version', ['scoring_case_v6', 'scoring_case_v7', 'scoring_case_v8'])
def test_rejected_range_is_not_resurrected_from_an_active_raw_path(version):
    row = research_row()
    row['decision']['version'] = version
    row['desk_analysis']['combination']['scoring_paths'] = {
        'status':'active', 'probability_low':.8, 'probability_high':.7,
        'rush_lambda':.3, 'rec_lambda':.2, 'paths':[]}
    before = deepcopy(row)
    detail = scoring_case(row)
    assert detail['paths'] == [] and '17 carries' in ' '.join(detail['support'])
    assert 'validated scoring scenario range is unavailable' in ' '.join(detail['counter'])
    assert '80%' not in str(detail) and '70%' not in str(detail)
    assert row == before


def test_generic_validated_college_scenario_without_nfl_path_lambdas_uses_saved_facts():
    row = research_row()
    row['decision']['selected'].update(stress_low=.45, stress_high=.60)
    row['desk_analysis']['combination']['scoring_paths'] = {
        'status':'active', 'league_id':'fbs', 'calibration_gate_passed':True,
        'baseline_probability':.52, 'probability_low':.45, 'probability_high':.60}
    detail = scoring_case(row)
    assert detail['paths'] == [] and len(detail['support']) == 3


def test_provisional_alternative_keeps_its_separate_label_and_does_not_borrow_main_comparison():
    row = research_row()
    row['explanation_role'] = 'value_alternative'
    row['decision']['most_likely_comparison'] = {'name':'Favorite', 'text':'Main candidate comparison'}
    customer = build(row)
    assert customer['label'] == 'Provisional research alternative'
    assert customer['most_likely_comparison'] is None


def test_customer_copy_preserves_actual_displaced_favorite_comparison():
    row = research_row()
    row['decision']['most_likely_comparison'] = {'name':'Favorite', 'text':'Its saved price fails the research comparison.'}
    customer = build(row)
    assert customer['most_likely_comparison'] == {
        'heading':'Why Research Player over Favorite?', 'text':'Its saved price fails the research comparison.'}


def test_prior_game_box_revision_observed_later_cannot_enter_pregame_history(db):
    from spe.db.models import Player, PlayerGameStat
    from spe.models.player_td.desk_live import load_history
    from test_publication_pipeline import NOW, seed
    game = seed(db)
    game.kickoff_utc = NOW - timedelta(days=7)
    game.status = 'final'
    db.add(Player(player_id='p', name='Runner', position_group='RB', position='RB'))
    db.flush()
    for revision, carries, observed in [(1, 10, NOW-timedelta(days=6)), (2, 99, NOW+timedelta(hours=1))]:
        db.add(PlayerGameStat(game_id='g', player_id='p', team_id='a', provider='cfbd',
            provider_record_id=f'box-{revision}', revision=revision, carries=carries,
            receptions=0, rush_td=1, rec_td=0, observed_at=observed, effective_at=game.kickoff_utc))
    db.flush()
    frozen = load_history(db, 'nfl', NOW)
    assert len(frozen) == 1 and frozen[0]['carries'] == 10
    assert frozen[0]['observed_at'] is not None and frozen[0]['source'] == 'cfbd'
    reconstructed = load_history(db, 'nfl', NOW, reconstructed=True)
    assert reconstructed[0]['carries'] == 99


def test_live_enrichment_uses_each_games_information_cutoff_and_shares_histories_by_cutoff(db, monkeypatch):
    from spe.models.player_td import desk_live
    from test_desk_combined import CUTOFF, combined_model, records
    from test_desk_opportunity import model, td_row
    from test_publication_pipeline import seed

    seed(db)
    now = CUTOFF + timedelta(hours=2)
    revised_at = CUTOFF + timedelta(hours=1)
    calls = []

    def history_at(_db, _league, cutoff):
        calls.append(cutoff)
        # The SQL-level observation/revision guard is exercised separately above.
        # This verifies that enrichment supplies the correct cutoff to that guard.
        return [{**record, 'carries':99 if cutoff >= revised_at else 8,
                 'observed_at':(revised_at if cutoff >= revised_at else CUTOFF-timedelta(days=1)).isoformat()}
                for record in records()]

    monkeypatch.setattr(desk_live, 'load_history', history_at)
    monkeypatch.setattr(desk_live, 'load_model', lambda *a, **k:model())
    monkeypatch.setattr(desk_live, 'load_combined_model', lambda *a, **k:combined_model())
    monkeypatch.setattr('spe.models.player_td.desk_market.context_for_game', lambda *a, **k:{
        'usable':True, 'home_implied_points':28, 'away_implied_points':28})
    early = td_row()
    early['kickoff_utc'] = CUTOFF.isoformat()
    duplicate = deepcopy(early)
    duplicate['outcome_id'] = 'another-book'
    later = deepcopy(early)
    later.update(game_id='later', outcome_id='later-book', kickoff_utc=(now+timedelta(hours=1)).isoformat())
    desk_live.enrich_desk_rows(db, [early, duplicate, later], now)
    assert early['desk_analysis']['features']['carries'] == 8
    assert duplicate['forecast']['p_estimate'] == early['forecast']['p_estimate']
    assert later['desk_analysis']['features']['carries'] == pytest.approx(99)
    assert calls == [CUTOFF, now]
