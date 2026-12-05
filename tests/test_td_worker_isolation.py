"""TD child isolation, partial publication, and original-record preservation."""
from copy import deepcopy
from datetime import timedelta
import os
from pathlib import Path
import subprocess
import sys

from spe.db.models import BoardSnapshot, Game, League
from spe.models.player_td.desk_replay import _store_day_card, day_card_key
from test_publication_pipeline import NOW, seed
from worker import touchdown_lane


def test_td_parent_does_not_import_model_or_frames():
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(root / "packages/core"), str(root / "services/worker")))}
    subprocess.run([sys.executable, "-c", "import sys; import worker.touchdown_lane; "
                    "assert 'pandas' not in sys.modules; "
                    "assert 'spe.models.player_td.desk_replay' not in sys.modules"], check=True, env=env)


def test_mixed_leagues_and_days_are_separate_and_failed_stage_does_not_skip_next(db, monkeypatch):
    tasks = [('2026-12-05', 'fbs'), ('2026-12-06', 'nfl')]
    monkeypatch.setattr(touchdown_lane, 'scheduled_tasks', lambda *args: tasks)
    calls = []
    def stage(name, directory, deadline, *args):
        calls.append((name, args))
        if name == 'hydrate':
            return {'input_versions': {'nfl.json': {'sha256':'known'}}}
        if args[1] == 'fbs':
            raise subprocess.CalledProcessError(137, 'worker')
        return {'counts': {'complete':True, 'picks':12, 'unavailable':0, 'simulation_unavailable':0}}
    monkeypatch.setattr(touchdown_lane, 'run_stage', stage)
    result = touchdown_lane.refresh_isolated(db)
    assert result['status'] == 'degraded'
    assert result['dates']['2026-12-06:nfl']['picks'] == 12
    assert calls == [('hydrate', ()), ('score', tasks[0]), ('score', tasks[1])]
    assert result['input_versions']['nfl.json']['sha256'] == 'known'


def test_task_planning_excludes_started_cancelled_and_out_of_horizon(db):
    game = seed(db)
    game.kickoff_utc = NOW + timedelta(hours=1)
    db.flush()
    assert touchdown_lane.scheduled_tasks(db, NOW) == [('2026-11-15', 'nfl')]
    for status in ('in_progress', 'final', 'postponed', 'canceled'):
        game.status = status
        db.flush()
        assert touchdown_lane.scheduled_tasks(db, NOW) == []
    game.status = 'scheduled'
    game.kickoff_utc = NOW + timedelta(hours=49)
    db.flush()
    assert touchdown_lane.scheduled_tasks(db, NOW) == []


def test_league_checkpoint_updates_all_without_refreshing_other_league(db):
    game = seed(db)
    db.add(League(league_id='fbs', sport_id='s', name='College', classification='college'))
    db.flush()
    db.add(Game(game_id='college', league_id='fbs', season_id='season', week=1,
                home_team_id='a', away_team_id='b', venue_id='v', kickoff_utc=game.kickoff_utc,
                status='scheduled', data_tier='upcoming'))
    db.flush()
    row = {'game_id':'g', 'league_id':'nfl', 'player_id':'p', 'kickoff_utc':game.kickoff_utc.isoformat(),
           'result':'pending', 'retrospective':False, 'forecast':{'p_estimate':.63}}
    payload = {'date':'2026-11-15', 'league':'nfl', 'rows':[row], 'unavailable_games':[],
               'refresh_complete':True, 'games':1}
    _store_day_card(db, payload)
    db.flush()
    combined = db.get(BoardSnapshot, day_card_key('2026-11-15','all')).payload
    assert combined['rows'] == [row]
    assert combined['refresh_complete'] is False
    assert combined['unavailable_games'][0]['game_id'] == 'college'
    nfl = db.get(BoardSnapshot, day_card_key('2026-11-15','nfl'))
    original, stamp = deepcopy(nfl.payload), nfl.updated_at
    college_row = {**row, 'game_id':'college', 'league_id':'fbs', 'player_id':'other'}
    _store_day_card(db, {**payload, 'league':'fbs', 'rows':[college_row]})
    db.flush()
    combined = db.get(BoardSnapshot, day_card_key('2026-11-15','all')).payload
    assert {r['game_id'] for r in combined['rows']} == {'g','college'}
    assert combined['refresh_complete'] is True
    assert nfl.payload == original and nfl.updated_at == stamp
    # A subsequent college refresh must not label the untouched NFL data current.
    _store_day_card(db, {**payload, 'league':'fbs', 'rows':[college_row], 'refresh_run_id':'new-run'})
    db.flush()
    combined = db.get(BoardSnapshot, day_card_key('2026-11-15','all'))
    assert combined.payload['refresh_complete'] is False
    assert combined.updated_at == stamp
    assert combined.payload['league_refresh']['fbs']['refresh_run_id'] == 'new-run'
    _store_day_card(db, {**payload, 'refresh_run_id':'new-run'})
    assert db.get(BoardSnapshot, day_card_key('2026-11-15','all')).payload['refresh_complete'] is True


def test_deadline_does_not_launch_another_child(tmp_path):
    import pytest
    with pytest.raises(TimeoutError):
        touchdown_lane.run_stage('score', tmp_path, 0, '2026-12-05', 'nfl')


def test_no_upcoming_games_need_no_input_transfer(db, monkeypatch):
    monkeypatch.setattr(touchdown_lane, 'scheduled_tasks', lambda *args: [])
    def forbidden(*args):
        raise AssertionError('No work should launch without a slate')
    monkeypatch.setattr(touchdown_lane, 'run_stage', forbidden)
    assert touchdown_lane.refresh_isolated(db)['status'] == 'ok'


def test_names_include_inactive_teammates_but_exclude_unrelated_catalog(db):
    from types import SimpleNamespace
    from spe.db.models import Player
    from spe.models.player_td.desk_replay import _history_players
    for pid in ('active', 'inactive', 'other'):
        db.add(Player(player_id=pid, name=pid.title(), position='RB', position_group='RB'))
    db.flush()
    history = SimpleNamespace(players={('active','team'):[], ('inactive','team'):[], ('other','elsewhere'):[]})
    result = _history_players(db, history, {'team'})
    assert set(result) == {'active', 'inactive'}
    assert result['inactive'].name == 'Inactive'


def test_empty_other_league_does_not_keep_single_league_refresh_incomplete(db):
    game = seed(db)
    db.add(BoardSnapshot(key=day_card_key('2026-11-15','fbs'),
                        payload={'rows':[], 'unavailable_games':[], 'refresh_complete':True},
                        updated_at=NOW-timedelta(days=1)))
    db.flush()
    row = {'game_id':game.game_id, 'league_id':'nfl', 'result':'pending'}
    _store_day_card(db, {'date':'2026-11-15', 'league':'nfl', 'rows':[row],
                        'unavailable_games':[], 'refresh_complete':True, 'refresh_run_id':'current'})
    db.flush()
    combined = db.get(BoardSnapshot, day_card_key('2026-11-15','all'))
    assert combined.payload['refresh_complete'] is True
    assert combined.payload['league_refresh'].keys() == {'nfl'}
