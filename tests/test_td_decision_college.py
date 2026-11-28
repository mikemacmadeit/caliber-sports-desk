"""College editorial selection keeps role, price and betting approval separate."""
from copy import deepcopy
from datetime import timedelta

import pytest

from spe.db.base import as_utc
from spe.models.player_td.scoring_decision import choose, evaluate
from test_td_scoring_paths import priced


def college(pid='college', p=.5, price=160, *, recent=False, active=False):
    row = priced(pid, p, price)
    row['league_id'] = 'fbs'
    row['forecast'].update(model_gate_passed=False, research_only=True, play_enabled=False)
    analysis = row['desk_analysis']
    analysis['combination'].pop('scoring_paths')
    analysis['current_context'] = {'availability': None}
    analysis['features'] = {
        'games':6, 'carries':12., 'receptions':1., 'targets':0,
        'recent_role_observation_games':2, 'role_complete_boxes':2,
        'role_recent_appearance_rate':1., 'role_carries':14., 'role_receptions':1.,
        'days_since_appearance':7., 'rush_pbp_known':1, 'rush_pbp_games':4,
        'free_carries':12., 'free_inside5_carries':1.25, 'free_inside20_carries':3.,
        'target_pbp_known':0, 'target_pbp_games':0, 'free_targets':None,
        'free_inside20_targets':None, 'opponent_games':6, 'opp_position_td':1.1,
    }
    if recent:
        cutoff = as_utc(row['forecast']['data_cutoff'])
        games = []
        for i, days in enumerate((14, 7)):
            games.append({'game_id':f'prior-{i}', 'kickoff_utc':(cutoff-timedelta(days=days)).isoformat(),
                          'observed_at':(cutoff-timedelta(days=days-1)).isoformat(),
                          'source':'espn_pbp', 'channels':{'rush':{'known':True,
                              'opportunities':14, 'inside5':2, 'inside20':4,
                              'team_inside5':3, 'team_inside20':7}}})
        analysis['features']['current_opportunity_evidence'] = {
            'player_id':pid, 'cutoff':row['forecast']['data_cutoff'], 'games':games}
    if active:
        analysis['current_context']['availability'] = {
            'status':'active', 'reported_at':row['forecast']['data_cutoff'],
            'observed_at':row['forecast']['data_cutoff']}
    return row


def approved_scenario(row, low=.45):
    row['forecast'].update(model_gate_passed=True, research_only=False, play_enabled=True)
    row['desk_analysis']['combination']['scoring_paths'] = {
        'status':'active', 'league_id':'fbs', 'calibration_gate_passed':True,
        'baseline_probability':row['forecast']['p_estimate'],
        'probability_low':low, 'probability_high':row['forecast']['p_estimate']}


def test_legacy_college_workload_and_goal_line_evidence_support_provisional_research():
    row = college()
    before = deepcopy(row)
    decision = choose([row])['decision']
    case = decision['selected']
    assert decision['version'] == 'scoring_case_v8'
    assert decision['selection_kind'] == 'forecast_only'
    assert decision['research_candidate']['player_id'] == row['player_id']
    assert case['football_case']['supported'] and case['evidence_tier'] == 'historical_supported'
    assert case['research_provisional'] and case['research_basis'] == 'point_estimate'
    assert case['research_expected_return'] == pytest.approx(.3)
    assert case['price_status'] == 'unvalidated_point_value'
    assert not case['research_blockers'] and case['availability_blockers'] and case['probability_blockers']
    assert decision['recommended_bet'] is None
    assert all(case[key] is None for key in ('stress_low','stress_high','stress_edge',
                                           'conservative_expected_return','minimum_american'))
    assert row == before


def test_actual_legacy_nick_workload_is_recognized_but_saved_negative_value_passes():
    # Exact relevant values in the frozen 2026-11-28 Nick Woodford candidate.
    row = college('fbs:5305463', .510547143143193, -130)
    row['player_name'] = 'Nick Woodford'
    row['forecast'].update(data_cutoff='2026-11-28T16:54:13.755437+00:00')
    row.update(bookmaker='fanatics', source_timestamp='2026-11-28T16:37:44.848863+00:00',
               price_source_at='2026-11-28T16:37:36+00:00')
    row['desk_analysis']['features'].update(
        carries=12.877699713765287, receptions=.37331945528643, role_carries=17,
        role_receptions=0, days_since_appearance=9.683492539780092,
        free_carries=9.585365853658537, free_inside5_carries=1.2872628726287263,
        free_inside20_carries=3.937669376693768, opp_position_td=1.2949084916298033)
    decision = choose([row])['decision']
    case = decision['selected']
    assert case['football_case']['supported'] and not case['football_blockers']
    assert case['expected_return'] == pytest.approx(-.0967242852)
    assert case['price_blockers'] == ['The saved price does not beat the unvalidated point estimate']
    assert decision['research_candidate'] is None and decision['recommended_bet'] is None
    assert decision['selection_kind'] == 'forecast_only'


def test_college_highest_probability_can_remain_the_research_choice():
    favorite, other = college('favorite', .70, -150), college('other', .45, 150)
    decision = choose([favorite, other])['decision']
    assert decision['selected']['player_id'] == decision['most_likely']['player_id'] == 'favorite'
    assert decision['research_candidate']['player_id'] == 'favorite'
    assert 'highest-probability scorer also leads' in decision['reason']
    assert decision['research_comparison']['reason'] == 'point_estimate_return_comparison'
    assert decision['recommended_bet'] is None


def test_college_supported_lower_probability_can_win_research_without_displacing_main():
    favorite, other = college('favorite', .70, -150), college('other', .55, 160)
    before = deepcopy([favorite, other])
    decision = choose([favorite, other])['decision']
    assert decision['selected']['player_id'] == 'favorite'
    assert decision['research_candidate']['player_id'] == 'other'
    assert decision['most_likely']['player_id'] == 'favorite'
    assert '+0.430' in decision['research_comparison']['text'] and 'unvalidated point estimate' in decision['research_comparison']['text']
    assert decision['comparison']['reason'] == 'baseline_retained_without_approved_bet'
    assert [favorite, other] == before


@pytest.mark.parametrize('alternative_price,expected', [(150,'favorite'), (160,'alternative')])
def test_equal_support_materiality_changes_only_the_research_challenger(alternative_price, expected):
    favorite = college('favorite', .6, 100)
    alternative = college('alternative', .5, alternative_price)
    decision = choose([favorite, alternative])['decision']
    assert decision['selected']['player_id'] == 'favorite'
    assert decision['research_candidate']['player_id'] == expected
    if expected == 'favorite':
        assert decision['research_comparison']['reason'] == 'higher_probability_small_price_difference'
    assert decision['primary_research_policy']['same_support_return_materiality'] == .10


def test_research_runner_uses_the_same_materiality_preference_as_the_research_choice():
    best = college('best', .60, 150)
    higher_return = college('higher_return', .40, 250)
    higher_chance = college('higher_chance', .50, 170)
    decision = choose([best, higher_return, higher_chance])['decision']
    assert decision['selected']['player_id'] == 'best'
    # Among the remaining candidates, +0.40 versus +0.35 is not enough to
    # sacrifice ten percentage points of scoring chance under the same rule.
    assert decision['runner_up']['player_id'] == 'higher_chance'
    assert decision['research_runner_up']['player_id'] == 'higher_chance'
    assert decision['comparison']['player_id'] == 'higher_chance'
    assert decision['value_candidate']['player_id'] == 'higher_chance'
    alternate = decision['value_candidate']['customer']['comparison']
    assert alternate['heading'] == 'Why best remains the main choice'
    assert 'remains the original eligible scorer forecast' in alternate['text']
    assert 'price comparison favors' not in alternate['text']


def test_approved_favorite_does_not_claim_to_lead_a_distinct_research_comparison():
    approved = college('approved', .70, -150, recent=True, active=True)
    approved_scenario(approved, low=.66)
    research = college('research', .55, 160, recent=True, active=True)
    decision = choose([approved, research])['decision']
    assert decision['recommended_bet']['player_id'] == decision['most_likely']['player_id'] == 'approved'
    assert decision['research_candidate']['player_id'] == 'research'
    assert 'also leads this research comparison' not in decision['reason']
    assert 'passes the recommendation checks' in decision['value_candidate']['customer']['comparison']['text']


def test_primary_policy_rejects_long_price_and_low_unvalidated_probability_without_rewriting_them():
    longshot = college('longshot', .5, 600)
    low = college('low', .34, 250)
    main = college('main', .5, 150)
    decision = choose([longshot, low, main])['decision']
    assert decision['selected']['player_id'] == 'main'
    by_id = {case['player_id']:case for case in decision['alternatives']}
    assert by_id['longshot']['expected_return'] == pytest.approx(2.5)
    assert by_id['longshot']['primary_research_blockers']
    assert by_id['low']['probability'] == .34 and by_id['low']['primary_research_blockers']
    assert not by_id['longshot']['bet_qualified'] and not by_id['low']['research_eligible']
    assert decision['value_candidate']['player_id'] == 'longshot'
    assert not decision['value_candidate']['bet_qualified']


def test_primary_boundaries_are_declared_inclusive_not_outcome_dependent():
    row = college('boundary', .35, 500)
    row.update(actual=0, result='loss')
    first = choose([row])['decision']
    row.update(actual=4, result='win')
    assert choose([row])['decision'] == first
    assert first['research_candidate'] and not first['selected']['primary_research_blockers']


def test_college_baseline_preserves_original_forecast_policy_despite_new_role_recognition():
    favorite, supported = college('favorite', .7, 100), college('supported', .5, 160)
    favorite['desk_analysis']['features'].update(rush_pbp_known=0, free_inside5_carries=None, free_inside20_carries=None)
    decision = choose([favorite, supported])['decision']
    assert decision['research_candidate']['player_id'] == 'supported'
    assert decision['baseline_selected']['player_id'] == 'favorite'
    assert decision['baseline_policy'] == 'original_v6_college_forecast'


def test_current_scoring_role_can_beat_a_larger_unvalidated_edge_from_older_evidence():
    current = college('current', .45, 140, recent=True)
    older = college('older', .60, 200)
    decision = choose([current, older])['decision']
    assert decision['selected']['player_id'] == 'older'
    challenger = decision['research_candidate']
    assert challenger['player_id'] == 'current'
    assert decision['most_likely']['player_id'] == 'older'
    assert challenger['research_expected_return'] < decision['research_runner_up']['research_expected_return']
    assert decision['research_comparison']['reason'] == 'better_current_scoring_area_evidence'
    assert challenger['probability'] == .45


def test_verified_college_matchup_can_justify_an_alternative_without_probability_bonus():
    favorite = college('favorite', .6, 150)
    matchup = college('matchup', .5, 160)
    matchup['desk_analysis']['scouting_inputs'] = {
        'cutoff':matchup['forecast']['data_cutoff'], 'benchmarks':[
            {'channel':'rush', 'allowed_percentile':.80, 'defenses':140, 'games':6, 'epa_allowed':.20}]}
    before = deepcopy([favorite, matchup])
    decision = choose([favorite, matchup])['decision']
    assert decision['selected']['player_id'] == 'favorite'
    challenger = decision['research_candidate']
    assert challenger['player_id'] == 'matchup'
    assert decision['most_likely']['player_id'] == 'favorite'
    assert challenger['research_expected_return'] < decision['research_runner_up']['research_expected_return']
    assert decision['research_comparison']['reason'] == 'supported_opponent_matchup'
    assert challenger['research_rank']['advantages'] == ['opponent_channel_benchmark']
    assert any('EPA' in reason['text'] for reason in challenger['football_case']['reasons'])
    assert [favorite, matchup] == before


def test_large_raw_opponent_touchdown_average_does_not_create_a_benchmark_advantage():
    first, second = college('first', .5, 160), college('second', .5, 150)
    second['desk_analysis']['features']['opp_position_td'] = 9.
    decision = choose([first, second])['decision']
    assert decision['research_candidate']['player_id'] == 'first'
    assert not next(case for case in decision['alternatives'] if case['player_id'] == 'second')['football_case']['matchup_supported']


def test_research_explains_challenging_the_favorite_without_displacing_it():
    favorite = college('favorite', .75, -400)
    best, runner = college('best', .55, 160), college('runner', .5, 160)
    decision = choose([favorite, best, runner])['decision']
    assert decision['selected']['player_id'] == 'favorite'
    assert decision['runner_up']['player_id'] == 'best'
    assert decision['comparison']['player_id'] == 'best'
    assert decision['most_likely_comparison'] is None
    challenger = decision['research_candidate']
    assert challenger['player_id'] == 'best'
    assert decision['research_runner_up']['player_id'] == 'runner'
    assert decision['research_comparison']['player_id'] == 'runner'
    assert challenger['most_likely_comparison']['player_id'] == 'favorite'
    assert 'does not beat' in challenger['most_likely_comparison']['text']


def test_long_price_and_ordinary_workload_cannot_create_a_supported_football_case():
    unsupported = college('unsupported', .30, 4500)
    unsupported['desk_analysis']['features'].update(rush_pbp_known=0, free_inside5_carries=None, free_inside20_carries=None)
    decision = choose([unsupported, college('supported', .5, 150)])['decision']
    case = next(c for c in decision['alternatives'] if c['player_id'] == 'unsupported')
    assert case['football_blockers'] and not case['research_eligible']
    assert decision['selected']['player_id'] == 'supported'


@pytest.mark.parametrize('status', ['questionable', 'uncertain', 'probable'])
def test_unresolved_injury_designation_blocks_college_research(status):
    row = college()
    row['desk_analysis']['current_context']['availability'] = {'status':status}
    decision = choose([row])['decision']
    assert decision['research_candidate'] is None and decision['recommended_bet'] is None
    assert any('injury designation' in s for s in decision['selected']['research_blockers'])


def test_forecast_questionable_cannot_be_hidden_by_missing_current_report():
    row = college()
    row['forecast']['availability_status'] = 'questionable'
    assert choose([row])['decision']['research_candidate'] is None
    row['forecast']['availability_status'] = 'out'
    assert choose([row]) is None


@pytest.mark.parametrize('problem', ['old_report', 'future_observation', 'future_unknown'])
def test_invalid_availability_provenance_is_not_merely_provisional_research(problem):
    row = college(active=True)
    cutoff = as_utc(row['forecast']['data_cutoff'])
    report = row['desk_analysis']['current_context']['availability']
    if problem == 'old_report':
        report['reported_at'] = (cutoff-timedelta(days=2)).isoformat()
    else:
        report['observed_at'] = (cutoff+timedelta(minutes=1)).isoformat()
        if problem == 'future_unknown':
            report['status'] = 'unknown'
    assert choose([row])['decision']['research_candidate'] is None


@pytest.mark.parametrize('problem', ['missing', 'old', 'future', 'no_book'])
def test_college_value_research_still_requires_a_fresh_real_saved_quote(problem):
    row = college()
    cutoff = as_utc(row['forecast']['data_cutoff'])
    if problem == 'missing':
        row['price_source_at'] = None
    elif problem == 'old':
        row['price_source_at'] = (cutoff-timedelta(hours=3)).isoformat()
    elif problem == 'future':
        row['price_source_at'] = (cutoff+timedelta(minutes=1)).isoformat()
    else:
        row['bookmaker'] = ''
    case = choose([row])['decision']['selected']
    assert not case['research_eligible'] and case['price_status'] == 'no_fresh_price'
    assert case['price_blockers']


def test_short_price_tiny_edge_is_not_a_college_research_pick():
    row = college('short', .94, -1200)
    case = choose([row])['decision']['selected']
    assert case['expected_return'] > 0 and not case['research_eligible']
    assert 'three-point' in case['price_blockers'][0]
    row['book_price'] = -200
    row['forecast']['p_estimate'] = 2/3 + .03
    assert choose([row])['decision']['research_candidate']


def test_college_flags_alone_do_not_create_approved_bets_or_conservative_estimates():
    row = college(recent=True, active=True)
    row['forecast'].update(model_gate_passed=True, research_only=False, play_enabled=True)
    decision = choose([row])['decision']
    assert decision['research_candidate'] and decision['recommended_bet'] is None
    assert decision['selected']['conservative_expected_return'] is None


@pytest.mark.parametrize('problem', ['nfl_scenarios', 'unvalidated', 'historical_role', 'unknown_availability', 'retrospective'])
def test_college_bet_gates_cannot_be_bypassed_by_an_active_scenario_object(problem):
    row = college(recent=problem != 'historical_role', active=problem != 'unknown_availability')
    approved_scenario(row)
    path = row['desk_analysis']['combination']['scoring_paths']
    if problem == 'nfl_scenarios':
        path['league_id'] = 'nfl'
    elif problem == 'unvalidated':
        path['calibration_gate_passed'] = False
    elif problem == 'retrospective':
        row['retrospective'] = True
    decision = choose([row])['decision']
    assert decision['research_candidate'] and decision['recommended_bet'] is None
    assert decision['selected']['qualification_blockers']


def test_only_validated_college_scenarios_and_current_verified_evidence_can_qualify_a_bet():
    row = college(recent=True, active=True)
    approved_scenario(row)
    case = choose([row])['decision']['recommended_bet']
    assert case['conservative_expected_return'] == pytest.approx(.17)
    assert case['stress_low'] == .45 and not case['qualification_blockers']


def test_missing_nfl_scenario_range_is_null_without_loosening_nfl_research_gate():
    row = priced('nfl', .5, 160)
    row['desk_analysis']['combination']['scoring_paths']['status'] = 'research_only'
    case = evaluate(row)
    assert case['stress_low'] is None and case['conservative_expected_return'] is None
    assert not case['research_eligible'] and not case['bet_qualified']
