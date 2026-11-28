from copy import deepcopy
from datetime import timedelta

import pytest

from spe.db.base import as_utc
from spe.models.player_td.customer_explanation import build
from spe.models.player_td.scoring_decision import choose
from test_td_scoring_paths import priced


def test_highest_probability_can_also_be_the_best_approved_bet():
    favorite = priced('favorite', .70, -150, .68)
    receiver = priced('receiver', .45, 160, .43)
    pick = choose([favorite, receiver])
    decision = pick['decision']
    assert decision['most_likely']['player_id'] == decision['recommended_bet']['player_id'] == 'favorite'
    assert decision['selection_kind'] == 'recommended_bet'
    assert decision['runner_up']['player_id'] == 'receiver'
    assert not decision['value_candidate']['bet_qualified']


def test_lower_probability_can_win_without_an_arbitrary_chance_gap_floor():
    favorite = priced('favorite', .75, -400, .72)
    receiver = priced('receiver', .38, 200, .35)
    pick = choose([favorite, receiver])
    assert pick['player_id'] == 'receiver'
    assert pick['decision']['recommended_bet']['conservative_expected_return'] == pytest.approx(.05)
    assert pick['decision']['most_likely']['player_id'] == 'favorite'


@pytest.mark.parametrize('flags', [
    {'model_gate_passed':False}, {'model_gate_passed':'true'},
    {'research_only':True}, {'play_enabled':False},
])
def test_research_approval_flags_cannot_be_bypassed_by_attractive_price(flags):
    row = priced('player', .5, 160, .45)
    row['forecast'].update(flags)
    pick = choose([row]); decision = pick['decision']
    assert decision['recommended_bet'] is None
    assert decision['research_candidate']['player_id'] == 'player'
    assert decision['selected']['price_supported']
    assert not decision['selected']['bet_qualified']
    assert decision['selected']['qualification_blockers']
    assert decision['no_bet_reason'] and build(pick)['label'] == 'Scorer forecast'


def test_simulation_needs_approval_of_the_combined_model_and_simulator():
    row = priced('player', .5, 160, .45)
    row['desk_analysis']['simulation'] = {'status':'active', 'calibration':{'simulation_specific':False}}
    assert choose([row])['decision']['recommended_bet'] is None
    row['forecast']['simulation_gate_passed'] = True
    assert choose([row])['decision']['recommended_bet']['player_id'] == 'player'


def test_explicit_failed_validation_cannot_be_overruled_by_other_flags():
    row = priced('player', .5, 160, .45)
    row['selection_safety'] = {'eligible':False, 'blockers':['model_failed_validation']}
    assert choose([row])['decision']['recommended_bet'] is None
    # The old selector's arbitrary 50% floor does not belong to v6.
    row['selection_safety']['blockers'] = ['chance_below_50_percent']
    assert choose([row])['decision']['recommended_bet']


@pytest.mark.parametrize('problem', ['unconfirmed', 'old_report', 'future_observation', 'no_role', 'one_game_role', 'unknown_repetition'])
def test_missing_current_football_evidence_produces_pass_not_research_bet(problem):
    row = priced('player', .5, 160, .45)
    cutoff = as_utc(row['forecast']['data_cutoff'])
    report = row['desk_analysis']['current_context']['availability']
    if problem == 'unconfirmed':
        report['status'] = 'questionable'
    elif problem == 'old_report':
        report['reported_at'] = (cutoff-timedelta(days=2)).isoformat()
    elif problem == 'future_observation':
        report['observed_at'] = (cutoff+timedelta(minutes=1)).isoformat()
    elif problem == 'no_role':
        row['desk_analysis']['combination']['scoring_paths']['paths'] = []
    elif problem == 'one_game_role':
        row['desk_analysis']['combination']['scoring_paths']['paths'][0]['recent_games'] = 1
    else:
        row['desk_analysis']['combination']['scoring_paths']['paths'][0].pop('recent_games')
    decision = choose([row])['decision']
    assert decision['recommended_bet'] is None and decision['research_candidate'] is None
    assert decision['status'] == 'pass' and decision['selection_kind'] == 'forecast_only'
    assert decision['selected']['research_blockers']


@pytest.mark.parametrize('problem', ['missing_source', 'old_source', 'future_source', 'future_capture'])
def test_capture_time_does_not_rescue_unverified_or_invalid_bookmaker_quote(problem):
    row = priced('player', .5, 160, .45)
    cutoff = as_utc(row['forecast']['data_cutoff'])
    if problem == 'missing_source':
        row['price_source_at'] = None
    elif problem == 'old_source':
        row['price_source_at'] = (cutoff-timedelta(hours=3)).isoformat()
    elif problem == 'future_source':
        row['price_source_at'] = (cutoff+timedelta(seconds=1)).isoformat()
    else:
        row['source_timestamp'] = (cutoff+timedelta(seconds=1)).isoformat()
    decision = choose([row])['decision']
    assert decision['recommended_bet'] is None and decision['research_candidate'] is None
    assert decision['selected']['price_status'] == 'no_fresh_price'


@pytest.mark.parametrize('bookmaker', [None, '', '   ', 42])
def test_v6_requires_an_identifiable_bookmaker_without_changing_legacy_quotes(bookmaker):
    from spe.models.player_td.scorer_value import quote_value
    row = priced('player', .5, 160, .45)
    row['bookmaker'] = bookmaker
    assert quote_value(row) is not None
    assert quote_value(row, require_source=True) is None
    decision = choose([row])['decision']
    assert decision['recommended_bet'] is None and decision['research_candidate'] is None
    assert 'The saved quote does not identify a bookmaker' in decision['selected']['qualification_blockers']


@pytest.mark.parametrize('low,high', [(float('nan'),.7),(.8,.7),(-.1,.7),(.5,1.1)])
def test_invalid_scenario_range_cannot_qualify_a_price(low, high):
    row = priced('player', .6, 160, .5)
    row['desk_analysis']['combination']['scoring_paths'].update(probability_low=low, probability_high=high)
    decision = choose([row])['decision']
    assert decision['recommended_bet'] is None and not decision['selected']['price_supported']


def test_heavy_favorite_passes_when_its_conservative_scenario_loses_at_the_price():
    row = priced('favorite', .94, -1200, .91)
    decision = choose([row])['decision']
    assert decision['most_likely']['probability'] == .94
    assert decision['recommended_bet'] is None and decision['research_candidate'] is None
    assert decision['selected']['expected_return'] > 0
    assert decision['selected']['conservative_expected_return'] < 0


def test_editorial_matchup_stats_do_not_double_count_a_probability_adjustment():
    first = priced('first', .45, 200, .4)
    second = priced('second', .45, 180, .4)
    paths = second['desk_analysis']['combination']['scoring_paths']['paths'][0]
    paths.update(opponent_rate_ratio=3, projected_opportunities=20)
    original = deepcopy([first, second])
    pick = choose([first, second])
    assert pick['player_id'] == 'first'
    assert [first, second] == original
    assert {c['probability'] for c in pick['decision']['alternatives']} == {.45}
    assert pick['decision']['selected']['conservative_expected_return'] == pytest.approx(.2)


def test_explanation_compares_actual_runner_up_and_marks_estimated_endzone_evidence():
    favorite = priced('favorite', .7, -300)
    first = priced('first', .5, 160, .45)
    second = priced('second', .48, 170, .44, team='NYJ')
    path = second['desk_analysis']['combination']['scoring_paths']['paths'][0]
    path.update(path='rec_endzone', label='end-zone targets')
    pick = choose([favorite, first, second])
    assert pick['player_id'] == 'second'
    assert pick['decision']['runner_up']['player_id'] == 'first'
    copy = build(pick)
    assert copy['comparison']['heading'] == 'Why second over first?'
    assert '+0.188' in copy['comparison']['text'] and '+0.170' in copy['comparison']['text']
    assert 'estimated end-zone targets from field position and air yards' in copy['why']
    assert any(f.get('estimated') for f in copy['structured_evidence']['facts'])
    assert copy['main_risk']
    assert copy['structured_evidence']['information_cutoff'] == second['forecast']['data_cutoff']
    assert not any(term in str(copy).lower() for term in ('man coverage', 'zone coverage', 'cornerback size'))
