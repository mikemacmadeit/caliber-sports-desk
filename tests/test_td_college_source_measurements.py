"""Actual ESPN drive and clock fields repair missing college rich measurements."""
from copy import deepcopy
from datetime import timedelta
import json
import sqlite3

import pandas as pd
import pytest

from spe.db.base import as_utc
from spe.ingest.free_college import (
    TEAM_MEASUREMENT_VERSION, _read_asset, has_current_team_measurements,
    source_team_measurements, supplement_team_measurements,
)
from spe.models.player_td.desk_evidence import EvidenceHistory
from test_free_desk_inputs import play


OBSERVED = '2026-11-14T22:00:00+00:00'
KICKOFF = '2026-11-01T18:00:00+00:00'
GAMES = {'123':{'game_id':'espn:fbs:123', 'home':'fbs:1', 'away':'fbs:2', 'kickoff_utc':KICKOFF}}


def snap(pid=1, clock=850, drive='actual-drive-1', **extra):
    return play(id=pid, **{'pass':False, 'sack':False, 'drive.id':drive,
        'clock.minutes':clock//60, 'clock.seconds':clock%60,
        'touchdown':False, 'is_turnover':False, **extra})


def measure(rows, games=None, aliases=None):
    return source_team_measurements(pd.DataFrame(rows), games or GAMES, aliases or {}, OBSERVED)


def prior(**extra):
    return {'game_id':'fbs:123', 'team_id':'fbs:1', 'opponent_id':'fbs:2', 'kickoff_utc':KICKOFF,
        'observed_at':'2026-11-03T00:00:00+00:00', 'pace':None, 'red_zone_drives':0,
        'red_zone_td_rate':None, 'field_coverage':1., 'drive_coverage':0., **extra}


def test_real_drive_ids_and_period_boundaries_control_pace_and_red_zone_trips():
    rows = [snap(), snap(2,825, touchdown=True), snap(3,100,drive='actual-drive-2'),
            snap(4,900,drive='actual-drive-2',period=2), snap(5,875,drive='actual-drive-2',period=2),
            snap(6,875,drive='overtime-drive',period=5, touchdown=True),
            snap(7,800,drive='nullified-drive',penalty_no_play=True),
            snap(8,799,drive='kneel-drive',kneel_down=True),
            snap(9,798,drive='conversion-drive', **{'type.text':'Two-Point Rush'})]
    row = measure(rows)[0]
    assert row['pace'] == 25 and row['pace_intervals'] == 2
    assert row['red_zone_drives'] == 2 and row['red_zone_td_rate'] == .5
    assert row['plays'] == 5 and row['drive_coverage'] == row['clock_coverage'] == 1
    assert row['source_fields']['drive'] == 'drive.id'
    assert row['source_fields']['clock'] == ['clock.minutes', 'clock.seconds']


def test_pace_matches_existing_one_through_sixty_second_interval_definition():
    row = measure([snap(1,900,'one'),snap(2,899,'one'),snap(3,900,'sixty'),snap(4,840,'sixty'),
        snap(5,900,'too-long'),snap(6,839,'too-long'),snap(7,800,'same'),snap(8,800,'same')])[0]
    assert row['pace'] == 30.5 and row['pace_intervals'] == 2


def test_sacks_are_scrimmage_snaps_for_pace_but_defensive_touchdowns_do_not_count():
    row = measure([snap(), snap(2,825,rush=False,target=False,sack=True,
        **{'pass':True,'type.text':'Sack','touchdown':True,'is_turnover':True})])[0]
    assert row['plays'] == 2 and row['pace'] == 25
    assert row['red_zone_td_rate'] == 0


def test_duplicate_play_revisions_are_counted_once_using_last_source_record():
    row = measure([snap(), snap(2,800), snap(2,825)])[0]
    assert row['plays'] == 2 and row['pace'] == 25


@pytest.mark.parametrize('changes,pace,trips', [
    ({'drive.id':None},None,None),
    ({'drive.id':''},None,None),
    ({'clock.minutes':None},None,1),
    ({'clock.minutes':15,'clock.seconds':1},None,1),
    ({'clock.seconds':60},None,1),
    ({'start.yardsToEndzone':None},25,None),
    ({'start.yardsToEndzone':60},25,0),
])
def test_measured_zero_and_unknown_timing_or_field_position_remain_distinct(changes, pace, trips):
    row = measure([snap(**changes),snap(2,825,**changes)])[0]
    assert row['pace'] == pace and row['red_zone_drives'] == trips
    assert row['red_zone_td_rate'] is None if trips in (None,0) else row['red_zone_td_rate'] == 0


def test_a_missing_clock_cannot_bridge_two_observed_snaps():
    row = measure([snap(), snap(2,840,**{'clock.minutes':None}),snap(3,825)])[0]
    assert row['clock_coverage'] == pytest.approx(2/3)
    assert row['pace'] is None and row['pace_intervals'] == 0


def test_actual_game_sides_are_checked_and_aliases_are_canonicalized():
    assert measure([snap(homeTeamId=999),snap(2,825,homeTeamId=999)]) == []
    assert measure([snap(pos_team_id=999)]) == []
    games = {'123':{**GAMES['123'],'home':'canonical-home','away':'canonical-away'}}
    row = measure([snap(),snap(2,825)],games,{'fbs:1':'canonical-home','fbs:2':'canonical-away'})[0]
    assert row['team_id'] == 'canonical-home' and row['opponent_id'] == 'canonical-away'


def test_missing_pass_channel_does_not_create_a_partial_team_pace_estimate():
    f = pd.DataFrame([snap(),snap(2,825)]).drop(columns='pass')
    assert source_team_measurements(f,GAMES,{},OBSERVED) == []


def test_optional_provider_columns_can_be_absent_without_losing_player_opportunities(tmp_path):
    path = tmp_path/'source.parquet'
    pd.DataFrame([snap()]).drop(columns=['drive.id','clock.minutes','clock.seconds']).to_parquet(path)
    frame = _read_asset(path)
    assert len(frame) == 1 and frame.iloc[0]['rusher_player_id'] == 42
    row = source_team_measurements(frame,GAMES,{},OBSERVED)[0]
    assert row['pace'] is None and row['red_zone_drives'] is None


def test_supplement_preserves_measured_values_and_exposes_later_source_observation():
    before = prior(pace=31)
    copy = deepcopy(before)
    measurement = measure([snap(),snap(2,825,touchdown=True)])[0]
    row = supplement_team_measurements([before],[measurement])[0]
    assert row['pace'] == 31
    assert row['red_zone_drives'] == 1 and row['red_zone_td_rate'] == 1
    assert row['observed_at'] == OBSERVED
    assert row['sportsdataverse_team_measurements']['observed_at'] == OBSERVED
    assert row['sportsdataverse_team_measurements']['applied_metrics'] == ['red_zone_drives','red_zone_td_rate']
    assert row['drive_coverage'] == before['drive_coverage'] == 0
    assert row['sportsdataverse_team_measurements']['drive_coverage'] == 1
    assert before == copy


def test_red_zone_rate_and_trip_count_are_replaced_as_one_source_pair():
    before = prior(red_zone_drives=7,red_zone_td_rate=None,drive_coverage=1.)
    row = supplement_team_measurements([before],measure([snap(),snap(2,825,touchdown=True)]))[0]
    assert row['red_zone_drives'] == 1 and row['red_zone_td_rate'] == 1


@pytest.mark.parametrize('key,value',[('opponent_id','another-team'),('kickoff_utc','2026-11-02T18:00:00+00:00'),('game_id','another-game')])
def test_supplement_cannot_join_different_game_or_opponent(key,value):
    source = measure([snap(),snap(2,825)])[0]
    source[key] = value
    original = prior()
    assert supplement_team_measurements([original],[source]) == [original]


def test_recovered_observation_is_unavailable_before_its_capture_and_reaches_live_features_afterward():
    source = measure([snap(),snap(2,825)])[0]
    source2 = {**source,'game_id':'espn:fbs:124','kickoff_utc':'2026-11-08T18:00:00+00:00'}
    teams = supplement_team_measurements([prior(),prior(game_id='fbs:124',kickoff_utc=source2['kickoff_utc'])],[source,source2])
    history = EvidenceHistory({'teams':teams})
    early = history.features('fbs:1','fbs:2',as_utc(OBSERVED)-timedelta(minutes=1))
    later = history.features('fbs:1','fbs:2',as_utc(OBSERVED)+timedelta(minutes=1))
    assert early['offense_pace'] is None and early['offense_red_zone_drives'] is None
    assert later['offense_pace'] == later['defense_pace'] == 25
    assert later['offense_red_zone_drives'] == 1
    receipt = later['matchup_evidence_coverage']['offense']['source_games'][0]
    supplement = receipt['sportsdataverse_team_measurements']
    assert receipt['drive_coverage'] == 0 and supplement['drive_coverage'] == 1
    assert supplement['observed_at'] == OBSERVED
    assert supplement['source'] == 'sportsdataverse_espn'
    assert supplement['version'] == TEAM_MEASUREMENT_VERSION
    assert supplement['applied_metrics'] == ['pace','red_zone_drives','red_zone_td_rate']


def test_export_wires_measured_source_into_the_actual_rich_team_artifact(db,tmp_path):
    from spe.ingest.desk_evidence import export
    from test_publication_pipeline import seed
    seed(db)
    measurement = measure([snap(),snap(2,825)])[0]
    (tmp_path/'fbs.json').write_text(json.dumps({'teams':[prior()], 'players':[]}))
    (tmp_path/'fbs_free_opportunities.json').write_text(json.dumps({
        'players':[], 'opportunity_games':[], 'sources':[], 'team_measurements':[measurement],
        'team_measurement_version':TEAM_MEASUREMENT_VERSION}))
    raw = db.connection().connection.driver_connection
    previous = raw.row_factory
    raw.row_factory = sqlite3.Row
    try:
        export(raw,tmp_path)
    finally:
        raw.row_factory = previous
    payload = json.loads((tmp_path/'fbs.json').read_text())
    assert payload['teams'][0]['pace'] == 25
    assert payload['teams'][0]['red_zone_drives'] == 1
    assert has_current_team_measurements(tmp_path/'fbs.json')


def test_legacy_or_partial_artifact_is_not_marked_current_by_file_freshness(tmp_path):
    path = tmp_path/'fbs.json'
    path.write_text(json.dumps({'teams':[]}))
    assert not has_current_team_measurements(path)
    path.write_text('{broken')
    assert not has_current_team_measurements(path)
    path.write_text('[]')
    assert not has_current_team_measurements(path)
    path.write_text(json.dumps({'team_measurement_version':TEAM_MEASUREMENT_VERSION}))
    assert has_current_team_measurements(path)


def test_sql_export_cannot_turn_blank_drive_ids_into_red_zone_trips_or_pace(db, tmp_path):
    from spe.db.models import Play
    from spe.ingest.desk_evidence import export
    from test_publication_pipeline import seed, NOW
    game = seed(db)
    game.status = 'final'
    game.kickoff_utc = NOW-timedelta(days=7)
    # Enough observed drives to pass the 98% coverage gate despite four bad IDs.
    snaps = [(f'actual-{i}', 3500, 50, False) for i in range(200)]
    snaps += [('actual-scoring-drive', 3000, 10, False), ('actual-scoring-drive', 2975, 10, True)]
    for blank in ('', ' \t\r\n '):
        snaps += [(blank, 2000, 10, False), (blank, 1999, 10, True)]
    for index, (drive, clock, yard, touchdown) in enumerate(snaps):
        db.add(Play(game_id=game.game_id, play_id=str(index), period=1,
            clock_seconds=clock % 900, offense_id=game.home_team_id, defense_id=game.away_team_id,
            play_type='rush', yards=1, yardline=yard, epa=.1, is_rush=True, is_scrimmage=True,
            is_td=touchdown, is_turnover=False, drive_id=drive, game_seconds_remaining=clock,
            provider='test', provider_record_id=str(index), observed_at=NOW, effective_at=NOW))
    db.flush()
    raw = db.connection().connection.driver_connection
    previous = raw.row_factory
    raw.row_factory = sqlite3.Row
    try:
        export(raw, tmp_path)
    finally:
        raw.row_factory = previous
    row = json.loads((tmp_path/'nfl.json').read_text())['teams'][0]
    assert row['drive_coverage'] == pytest.approx(202/206)
    assert row['drive_coverage'] >= .98
    assert row['red_zone_drives'] == 1 and row['red_zone_td_rate'] == 1
    assert row['pace'] == 25
