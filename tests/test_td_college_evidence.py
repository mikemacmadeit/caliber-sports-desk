from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from spe.db.base import as_utc
from spe.ingest.free_college import summarize
from spe.models.player_td.college_evidence import assess_college
from spe.models.player_td.current_opportunities import current_features
from spe.models.player_td.desk_evidence import EvidenceHistory
from spe.models.player_td.desk_opportunity import vector
from spe.models.player_td.role_features import recent_role
from spe.models.player_td.scorer_candidate import vector as candidate_vector


CUTOFF = as_utc('2026-11-28T16:54:13Z')


def college_row():
    """The useful fields retained in the actual Nov 28 Nick Woodford card."""
    return {'player_id': 'fbs:5305463', 'team_id': 'fbs:1', 'league_id': 'fbs',
            'position': 'RB', 'forecast': {'p_estimate': .510547143143193,
                                          'data_cutoff': CUTOFF.isoformat()},
            'desk_analysis': {'features': {
                'recent_role_observation_games': 2, 'role_complete_boxes': 2,
                'role_recent_appearance_rate': 1., 'role_carries': 17.,
                'role_receptions': 0., 'days_since_appearance': 7.,
                'rush_pbp_known': 1., 'rush_pbp_games': 4,
                'free_carries': 9.58536585, 'free_inside5_carries': 1.28726287,
                'free_inside20_carries': 3.93766937,
                'target_pbp_known': 0., 'target_pbp_games': 1,
                'role_inside5_carries': None, 'current_rush_known': 0.,
                'current_carries': None, 'current_inside5_carries': None},
                'current_context': {'availability': None}}}


def evidence_history():
    teams, players = [], []
    for index, day in enumerate((14, 21)):
        team = {'game_id': f'espn:fbs:{index}', 'team_id': 'fbs:1',
                'opponent_id': 'fbs:2', 'kickoff_utc': f'2026-11-{day}T18:00:00Z',
                'observed_at': f'2026-11-{day+1}T18:00:00Z',
                'source': 'sportsdataverse_espn', 'rush_coverage': 1.,
                'target_coverage': .4, 'field_coverage': 1., 'rush_field_coverage': 1.,
                'target_field_coverage': 1., 'rushes': 30., 'targets': 20.,
                'inside5_carries': 4., 'inside20_carries': 8.,
                'inside5_targets': 2., 'inside20_targets': 4.}
        teams.append(team)
        players.append({**team, 'player_id': 'fbs:5305463', 'carries': 12.+index*6,
                        'targets': 2., 'inside5_carries': 1.+index,
                        'inside20_carries': 3.+index, 'inside5_targets': 0.,
                        'inside20_targets': 1.})
    evidence = EvidenceHistory({'opportunity_games': teams, 'players': players})
    team_boxes = [{**r, 'kickoff_utc': as_utc(r['kickoff_utc'])} for r in teams]
    recent = lambda rows, cutoff: [r for r in rows if as_utc(r['kickoff_utc']) < cutoff-timedelta(hours=6)][-6:]
    return SimpleNamespace(evidence=evidence, teams={'fbs:1': team_boxes}, recent=recent)


def recent_row():
    row = college_row()
    row['desk_analysis']['features'].update(current_features(
        evidence_history(), row['player_id'], row['team_id'], 'RB', CUTOFF))
    return row


def test_legacy_college_work_and_measured_goal_line_are_recognized_without_nfl_paths():
    row = college_row()
    before = deepcopy(row)
    result = assess_college(row)
    assert result['supported'] and result['current_role_supported']
    assert result['evidence_tier'] == 'historical_supported'
    assert result['measured_games'] == 4 and not result['recent_scoring_role_verified']
    assert result['reasons'][0]['text'].startswith('Averaged 17.0 carries per game')
    fact = next(f for f in result['facts'] if f['metric'] == 'free_inside5_carries')
    assert fact['unit'] == 'weighted per game' and not fact['repetition_verified']
    assert any('both latest team games' in s for s in result['cautions'])
    assert any('availability is not confirmed' in s for s in result['cautions'])
    assert row == before


@pytest.mark.parametrize('carries, supported', [(5.9, False), (6., True)])
def test_main_case_needs_declared_current_volume_and_preserves_small_role_facts(carries, supported):
    row = college_row()
    row['desk_analysis']['features']['role_carries'] = carries
    result = assess_college(row)
    assert result['supported'] is supported
    assert result['current_role_supported']
    assert result['substantive_current_role_supported'] is supported
    assert any(f['metric'] == 'role_carries' and f['value'] == carries for f in result['facts'])
    assert result['coverage_rules']['minimum_carries_per_game'] == 6.


def test_a_few_old_scoring_area_touches_are_background_not_a_primary_case():
    row = college_row()
    row['desk_analysis']['features'].update(free_inside5_carries=.2, free_inside20_carries=.4)
    result = assess_college(row)
    assert not result['supported'] and result['evidence_tier'] == 'workload_only'
    assert len([f for f in result['facts'] if f['metric'].startswith('free_inside')]) == 2
    assert any('below the declared main-card' in s for s in result['cautions'])


def test_explicit_later_box_observation_cannot_be_laundered_through_legacy_average():
    row = college_row()
    row['desk_analysis']['features']['recent_role_evidence'] = {
        'player_id': row['player_id'], 'team_id': row['team_id'],
        'games': [{'game_id': 'g', 'kickoff_utc': (CUTOFF-timedelta(days=7)).isoformat(),
                   'observed_at': (CUTOFF+timedelta(minutes=1)).isoformat()}]}
    result = assess_college(row)
    assert not result['supported'] and not result['current_role_supported']


@pytest.mark.parametrize('updates', [
    {'role_complete_boxes': 1}, {'recent_role_observation_games': 1},
    {'role_recent_appearance_rate': .5}, {'days_since_appearance': 30},
    {'role_carries': 0},
])
def test_old_scoring_area_work_alone_does_not_establish_a_current_role(updates):
    row = college_row()
    row['desk_analysis']['features'].update(updates)
    assert not assess_college(row)['supported']


@pytest.mark.parametrize('updates', [
    {'rush_pbp_known': 0}, {'rush_pbp_games': 1}, {'rush_pbp_games': 30},
    {'free_inside5_carries': None, 'free_inside20_carries': None},
    {'free_inside5_carries': 12., 'free_inside20_carries': 20.},
])
def test_missing_insufficient_or_invalid_scoring_area_counts_are_not_evidence(updates):
    row = college_row()
    row['desk_analysis']['features'].update(updates)
    result = assess_college(row)
    assert not result['supported'] and result['evidence_tier'] == 'workload_only'


def test_verified_recent_rush_evidence_survives_missing_receiving_coverage():
    row = recent_row()
    result = assess_college(row)
    assert result['supported'] and result['evidence_tier'] == 'recent_verified'
    fact = next(f for f in result['facts'] if f['metric'] == 'inside5_carries')
    assert fact['value'] == 3 and fact['team_opportunities'] == 8
    assert fact['team_share'] == .375 and fact['games_with_opportunities'] == 2
    assert fact['game_ids'] == ['espn:fbs:0', 'espn:fbs:1']
    assert len(fact['observations']) == 2
    detail = row['desk_analysis']['features']['current_opportunity_evidence']
    assert all(g['channels']['rush']['known'] for g in detail['games'])
    assert not any(g['channels']['target']['known'] for g in detail['games'])


def test_latest_two_known_zero_area_opportunities_override_older_positive_average():
    row = recent_row()
    for game in row['desk_analysis']['features']['current_opportunity_evidence']['games']:
        game['channels']['rush'].update(inside5=0., inside20=0.)
    result = assess_college(row)
    assert not result['supported'] and result['evidence_tier'] == 'workload_only'
    assert any('older averages' in s for s in result['cautions'])


def test_one_recent_scoring_area_game_does_not_claim_repetition():
    row = recent_row()
    row['desk_analysis']['features']['current_opportunity_evidence']['games'][0]['channels']['rush'].update(inside5=0., inside20=0.)
    result = assess_college(row)
    assert result['supported'] and result['evidence_tier'] == 'historical_supported'
    assert not result['recent_scoring_role_verified']
    assert any('concentrated in one game' in s for s in result['cautions'])


def test_absent_team_zone_denominator_does_not_invent_a_share():
    row = recent_row()
    for game in row['desk_analysis']['features']['current_opportunity_evidence']['games']:
        game['channels']['rush']['team_inside5'] = None
    fact = next(f for f in assess_college(row)['facts'] if f['metric'] == 'inside5_carries')
    assert fact['team_share'] is None and fact['team_opportunities'] is None


@pytest.mark.parametrize('problem', ['future_team', 'future_player', 'duplicate_game', 'wrong_player'])
def test_late_or_mismatched_per_game_evidence_cannot_become_recent_verified(problem):
    row = recent_row()
    detail = row['desk_analysis']['features']['current_opportunity_evidence']
    if problem == 'future_team':
        detail['games'][1]['observed_at'] = (CUTOFF+timedelta(seconds=1)).isoformat()
    elif problem == 'future_player':
        detail['games'][1]['player_observed_at'] = (CUTOFF+timedelta(seconds=1)).isoformat()
    elif problem == 'duplicate_game':
        detail['games'][1]['game_id'] = detail['games'][0]['game_id']
    else:
        detail['player_id'] = 'other'
    result = assess_college(row)
    assert result['evidence_tier'] == 'historical_supported'
    assert not result['recent_scoring_role_verified']


def test_current_opportunities_use_latest_team_games_not_old_player_appearances():
    history = evidence_history()
    history.teams['fbs:1'].append({'game_id': 'espn:fbs:2', 'kickoff_utc': CUTOFF-timedelta(days=3)})
    result = current_features(history, 'fbs:5305463', 'fbs:1', 'RB', CUTOFF)
    games = result['current_opportunity_evidence']['games']
    assert [g['game_id'] for g in games] == ['espn:fbs:1', 'espn:fbs:2']
    assert not games[1]['channels']['rush']['known']
    assert games[1]['channels']['rush']['opportunities'] is None
    assert result['current_rush_known'] == 0


def test_unobserved_player_row_is_unknown_even_when_team_feed_is_complete():
    history = evidence_history()
    history.evidence.players[('fbs:5305463', 'fbs:1')][-1]['observed_at'] = (CUTOFF+timedelta(hours=1)).isoformat()
    games = current_features(history, 'fbs:5305463', 'fbs:1', 'RB', CUTOFF)['current_opportunity_evidence']['games']
    assert games[-1]['channels']['rush']['opportunities'] is None
    assert not games[-1]['channels']['rush']['known']


def test_absent_player_is_zero_only_when_identity_coverage_is_complete():
    history = evidence_history()
    history.evidence.players[('fbs:5305463', 'fbs:1')] = []
    detail = current_features(history, 'fbs:5305463', 'fbs:1', 'RB', CUTOFF)['current_opportunity_evidence']
    assert detail['games'][0]['channels']['rush']['opportunities'] == 0.
    history.evidence.game_teams[('0', 'fbs:1')]['rush_coverage'] = .95
    detail = current_features(history, 'fbs:5305463', 'fbs:1', 'RB', CUTOFF)['current_opportunity_evidence']
    assert detail['games'][0]['channels']['rush']['opportunities'] is None


def test_new_metadata_is_not_a_numerical_model_input():
    before = college_row()['desk_analysis']['features']
    after = {**before, **current_features(evidence_history(), 'fbs:5305463', 'fbs:1', 'RB', CUTOFF)}
    without_metadata = {k: v for k, v in after.items() if k != 'current_opportunity_evidence'}
    assert np.array_equal(vector(after), vector(without_metadata))
    assert np.allclose(candidate_vector(after), candidate_vector(without_metadata), equal_nan=True)


def test_role_metadata_keeps_catches_distinct_from_missing_targets():
    row = {'game_id': 'g', 'kickoff_utc': CUTOFF-timedelta(days=7), 'carries': 0.,
           'receptions': 4., 'targets': None, 'provider': 'espn.complete_box',
           'observed_at': CUTOFF-timedelta(days=6)}
    history = SimpleNamespace(players={('p', 't'): [row]}, teams={'t': [{**row, 'complete_player_box': True}]},
                              recent=lambda rows, cutoff: rows)
    f = recent_role(history, 'p', 't', CUTOFF)
    game = f['recent_role_evidence']['games'][0]
    assert game['receptions'] == 4 and game['targets'] is None
    assert game['source'] == 'espn.complete_box' and game['observed_at']
    assert f['role_targets'] == 0  # Original fitted input convention unchanged.


def play(**updates):
    return {'game_id': 123, 'id': 1, 'pos_team_id': 1, 'homeTeamId': 1, 'awayTeamId': 2,
            'rush': True, 'target': False, 'penalty_no_play': False, 'penalty_negated_play': False,
            'kneel_down': False, 'sack': False, 'type.text': 'Rush', 'rusher_player_id': 42,
            'receiver_player_id': None, 'start.yardsToEndzone': 4,
            'status_type_completed': True, 'period': 1, **updates}


def test_team_zone_denominator_includes_unidentified_touches_and_excludes_invalid_plays():
    plays = [play(), play(id=2, rusher_player_id=None), play(id=3, penalty_no_play=True),
             play(id=4, **{'start.yardsToEndzone': None}),
             play(id=5, rush=False, target=True, rusher_player_id=None, receiver_player_id=None,
                  **{'start.yardsToEndzone': 10})]
    payload, _ = summarize(pd.DataFrame(plays), {'123': {'game_id': 'espn:fbs:123',
        'home': 'fbs:1', 'away': 'fbs:2', 'kickoff_utc': '2026-11-21T18:00:00Z'}},
        {('123', 'fbs:42', 'fbs:1')}, {'42': 'fbs:42'}, {}, CUTOFF.isoformat())
    team, player = payload['opportunity_games'][0], payload['players'][0]
    assert team['inside5_carries'] == 2 and player['inside5_carries'] == 1
    assert team['inside20_targets'] == 1 and player['inside20_targets'] == 0
    assert team['rushes'] == 3 and team['rush_field_coverage'] == pytest.approx(2/3)
    assert team['target_field_coverage'] == 1 and team['target_coverage'] == 0


def benchmark_row(percentile=.8):
    row = college_row()
    row['position'] = 'WR'
    row['desk_analysis']['features'].update(role_carries=0., role_receptions=5., rush_pbp_known=0.)
    row['desk_analysis']['scouting_inputs'] = {'cutoff': CUTOFF.isoformat(), 'benchmarks': [
        {'channel': 'pass', 'allowed_percentile': percentile, 'defenses': 140, 'games': 6, 'epa_allowed': .2}]}
    return row


def test_measured_receiving_role_plus_same_cutoff_league_epa_benchmark_supports_research_only_case():
    result = assess_college(benchmark_row())
    assert result['supported'] and result['receiving_matchup_supported']
    assert result['matchup_supported'] and result['evidence_tier'] == 'historical_supported'
    assert not result['scoring_area_supported'] and not result['recent_scoring_role_verified']
    assert any('not a position-specific touchdown' in r['text'] for r in result['reasons'])


@pytest.mark.parametrize('receptions, supported', [(2.9, False), (3., True)])
def test_favorable_benchmark_needs_a_substantive_receiving_role(receptions, supported):
    row = benchmark_row()
    row['desk_analysis']['features']['role_receptions'] = receptions
    result = assess_college(row)
    assert result['supported'] is supported
    assert result['receiving_matchup_supported'] is supported


@pytest.mark.parametrize('problem', ['future', 'not_top_quartile', 'tiny_comparison', 'one_game', 'wrong_channel'])
def test_matchup_advantage_needs_comparable_cutoff_channel_and_coverage(problem):
    row = benchmark_row()
    detail = row['desk_analysis']['scouting_inputs']
    b = detail['benchmarks'][0]
    if problem == 'future':
        detail['cutoff'] = (CUTOFF+timedelta(minutes=1)).isoformat()
    elif problem == 'not_top_quartile':
        b['allowed_percentile'] = .70357
    elif problem == 'tiny_comparison':
        b['defenses'] = 3
    elif problem == 'one_game':
        b['games'] = 1
    else:
        b['channel'] = 'rush'
    result = assess_college(row)
    assert not result['supported'] and not result['matchup_supported']
