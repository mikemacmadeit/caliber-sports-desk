"""Model changes cannot erase or rewrite an already issued selection."""
from copy import deepcopy
from datetime import timedelta

import pytest

from spe.db.models import BoardSnapshot
from spe.models.player_td.desk_replay import day_card_key, replay_day
from test_td_decision_integration import card
from test_publication_pipeline import NOW, seed


@pytest.mark.parametrize('day_saved',[False,True])
@pytest.mark.parametrize('policy',['scoring_case_v6','scoring_case_v7','scoring_case_v8'])
def test_started_card_survives_missing_model_and_retrain_request(db, monkeypatch, day_saved, policy):
    game=seed(db)
    game.kickoff_utc=NOW-timedelta(hours=1)
    game.status='in_progress'
    issued=card(game)
    issued['rows'][0].update(player_name='Player',team='A',position='RB')
    issued['rows'][0]['forecast']['p_estimate']=.65
    issued['rows'][0]['decision']['version']=policy
    issued['rows'][0]['decision']['reason']='Original saved decision.'
    frozen={'evaluated':True,'row':deepcopy(issued['rows'][0]),'model_artifact_sha256':'old'}
    db.add(BoardSnapshot(key='scorer-desk-v1:g',payload=deepcopy(frozen),updated_at=NOW-timedelta(hours=2)))
    if day_saved:
        db.add(BoardSnapshot(key=day_card_key('2026-11-15','nfl'),payload=deepcopy(issued),updated_at=NOW-timedelta(hours=2)))
    db.flush()
    def forbidden(*args,**kwargs):
        raise AssertionError('An issued started-game pick cannot depend on current model/retrain availability')
    for name in ('load_combined_model','load_replay_model','requested_retrain'):
        monkeypatch.setattr('spe.models.player_td.desk_replay.'+name,forbidden)
    monkeypatch.setattr('spe.desk.day_results.refresh_live_touchdowns',lambda *a,**k:None)
    result=replay_day(db,'2026-11-15',league='nfl',now=NOW,checkpoint=True)
    assert len(result['rows'])==1 and not result['unavailable_games']
    assert result['rows'][0]['player_id']=='p'
    assert result['rows'][0]['decision']==issued['rows'][0]['decision']
    assert db.get(BoardSnapshot,'scorer-desk-v1:g').payload==frozen
    assert db.get(BoardSnapshot,day_card_key('2026-11-15','nfl')).payload['rows'][0]['player_id']=='p'
