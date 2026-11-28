"""Result collection covers frozen decision lanes without changing the picks."""
from copy import deepcopy

from spe.models.player_td.desk_replay_results import _remember_pick


def test_saved_v7_lanes_are_collected_once_without_unselected_comparison_players():
    row = {'game_id': 'g', 'player_id': 'approved', 'player_name': 'Approved Player',
           'team': 'HOME', 'decision': {'version': 'scoring_case_v7',
               'recommended_bet': {'player_id': 'approved', 'name': 'Approved Player', 'bet_qualified': True},
               'most_likely': {'player_id': 'favorite', 'name': 'Favorite', 'team': 'HOME'},
               'value_candidate': {'player_id': 'value', 'name': 'Value', 'team': 'AWAY'},
               'research_candidate': {'player_id': 'research', 'name': 'Research', 'team': 'AWAY', 'bet_qualified': False},
               'baseline_selected': {'player_id': 'baseline', 'name': 'Baseline', 'team': 'AWAY'},
               'alternatives': [{'player_id': 'comparison', 'name': 'Not A Saved Lane'}]}}
    before = deepcopy(row)
    selected = {}
    _remember_pick(selected, row)
    _remember_pick(selected, row)
    assert set(selected) == {('g', pid) for pid in ('approved', 'favorite', 'value', 'research', 'baseline')}
    assert selected[('g', 'approved')] == row
    assert selected[('g', 'baseline')]['team'] == 'AWAY'
    assert selected[('g', 'research')]['player_name'] == 'Research'
    assert row == before


def test_duplicate_names_on_opposing_teams_use_the_saved_lane_team():
    from spe.identity.results import match_result

    row = {'game_id': 'g', 'player_id': 'main', 'player_name': 'Main', 'team': 'HOME',
           'decision': {'baseline_selected': {'player_id': 'baseline', 'name': 'Shared Name', 'team': 'AWAY'}}}
    selected = {}
    _remember_pick(selected, row)
    baseline = selected[('g', 'baseline')]
    people = [{'name': 'Shared Name', 'team': 'HOME', 'markets': {'anytime_td': 0}},
              {'name': 'Shared Name', 'team': 'AWAY', 'markets': {'anytime_td': 1}}]
    result = match_result(people, baseline['player_id'], baseline['player_name'], {}, baseline['team'])
    assert result['markets']['anytime_td'] == 1
