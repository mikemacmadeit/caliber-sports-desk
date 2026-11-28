"""Research attractiveness never silently promotes an untested selector."""
from copy import deepcopy

import pytest

from spe.models.player_td.customer_explanation import build
from spe.models.player_td.scoring_decision import choose
from test_td_decision_college import approved_scenario, college
from test_td_scoring_paths import priced


@pytest.mark.parametrize('favorite_price', [-145, -400, -1200])
def test_price_rejection_is_no_bet_instead_of_automatic_player_substitution(favorite_price):
    favorite = college('incumbent', .75, favorite_price)
    challenger = college('challenger', .38, 380)
    before = deepcopy([favorite, challenger])
    pick = choose([favorite, challenger])
    decision = pick['decision']
    assert pick['player_id'] == decision['baseline_selected']['player_id'] == 'incumbent'
    assert decision['research_candidate']['player_id'] == 'challenger'
    assert decision['value_candidate']['player_id'] == 'challenger'
    assert decision['recommended_bet'] is None
    assert decision['selection_kind'] == 'forecast_only'
    assert decision['headline_policy']['status'] == 'baseline_retained'
    assert decision['headline_policy']['research_promotion_allowed'] is False
    assert 'no bet is recommended' in decision['reason']
    assert build(pick)['label'] == 'Scorer forecast'
    alternate = decision['value_candidate']['customer']['comparison']
    assert alternate['heading'] == 'Why incumbent remains the main choice'
    assert 'has not demonstrated an improvement' in alternate['text']
    assert 'price comparison favors incumbent' not in alternate['text']
    assert [favorite, challenger] == before


def test_unapproved_nfl_research_also_cannot_replace_the_original_role_forecast():
    favorite = priced('incumbent', .72, -200, .68)
    challenger = priced('challenger', .45, 200, .42)
    for row in (favorite, challenger):
        row['forecast'].update(model_gate_passed=False, research_only=True, play_enabled=False)
    decision = choose([favorite, challenger])['decision']
    assert decision['selected']['player_id'] == 'incumbent'
    assert decision['research_candidate']['player_id'] == 'challenger'
    assert decision['recommended_bet'] is None


def test_keeping_the_baseline_does_not_restore_a_known_inactive_player():
    inactive = college('inactive', .9, -300)
    inactive['forecast']['availability_status'] = 'out'
    eligible = college('eligible', .6, 100)
    pick = choose([inactive, eligible])
    assert pick['player_id'] == pick['decision']['baseline_selected']['player_id'] == 'eligible'
    assert pick['decision']['most_likely']['player_id'] == 'eligible'
    assert pick['decision']['excluded_candidates'][0]['player_id'] == 'inactive'


def test_research_card_does_not_change_when_known_outcomes_are_reversed():
    favorite = college('incumbent', .72, -150)
    challenger = college('challenger', .42, 250)
    first = choose([favorite, challenger])['decision']
    favorite.update(actual=0, result='loss')
    challenger.update(actual=2, result='win')
    second = choose([challenger, favorite])['decision']
    assert first == second
    assert first['selected']['player_id'] == 'incumbent'
    assert first['research_candidate']['player_id'] == 'challenger'


def test_qualified_lower_probability_bet_still_requires_every_approval_gate():
    favorite = priced('favorite', .75, -400, .72)
    challenger = priced('challenger', .38, 200, .35)
    decision = choose([favorite, challenger])['decision']
    assert decision['selected']['player_id'] == 'challenger'
    assert decision['selection_kind'] == 'recommended_bet'
    assert decision['headline_policy']['status'] == 'approved_bet'
    challenger['forecast']['model_gate_passed'] = False
    blocked = choose([favorite, challenger])['decision']
    assert blocked['selected']['player_id'] == 'favorite'
    assert blocked['research_candidate']['player_id'] == 'challenger'
    assert blocked['recommended_bet'] is None


@pytest.mark.parametrize('league', ['fbs', 'nfl'])
@pytest.mark.parametrize('where', ['combination', 'forecast'])
@pytest.mark.parametrize('diagnostic', [
    {'changed_inference':True},
    {'validation_status':'unvalidated_missing_feature_inference'},
])
def test_legacy_approval_and_range_do_not_validate_a_changed_inference_policy(league, where, diagnostic):
    row = college(recent=True, active=True) if league == 'fbs' else priced('nfl', .5, 160, .45)
    if league == 'fbs':
        approved_scenario(row)
    assert choose([row])['decision']['recommended_bet']
    if where == 'combination':
        row['desk_analysis']['combination']['inference_diagnostics'] = diagnostic
    else:
        row['forecast']['probability_inference'] = diagnostic
    before = deepcopy(row)
    decision = choose([row])['decision']
    case = decision['selected']
    assert decision['recommended_bet'] is None
    assert all(case[key] is None for key in ('stress_low', 'stress_high', 'stress_edge',
                                           'conservative_expected_return', 'minimum_american'))
    assert any('missing-feature inference' in reason for reason in case['probability_blockers'])
    assert any('missing-feature inference' in reason for reason in case['approval_blockers'])
    assert case['inference_diagnostics'] == diagnostic
    if league == 'fbs':
        assert decision['research_candidate']['research_basis'] == 'point_estimate'
    assert row == before
