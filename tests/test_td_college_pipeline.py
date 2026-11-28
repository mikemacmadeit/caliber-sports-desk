"""Exercise college selection through generation, receipts, and public cards."""
from datetime import timedelta

from sqlalchemy import select

from spe.db.models import BoardSnapshot, Bookmaker, League, Market, OddsTick, Outcome, Player
from spe.models.player_td.decision_evaluation import evaluate
from spe.models.player_td.desk_evidence import EvidenceHistory
from spe.models.player_td.presentation import card_payload
from test_desk_combined import combined_model
from test_desk_opportunity import history_row
from test_publication_pipeline import NOW, seed


def test_live_college_generator_produces_research_and_freezes_measured_game_facts(db, monkeypatch):
    import spe.models.player_td.desk_replay as replay
    game = seed(db)
    db.add(League(league_id='fbs', sport_id='s', name='FBS', classification='college'))
    db.flush()
    game.league_id = 'fbs'
    db.add(Player(player_id='p', name='Measured Runner', position_group='RB', position='RB'))
    db.add(Bookmaker(bookmaker_id='book', name='Book'))
    db.add(Market(market_id='anytime_td', sport='football', market_type='player_yesno',
                  period='game', stat='td', grading_rule='yes'))
    db.flush()
    db.add(Outcome(outcome_id='o', game_id='g', player_id='p', market_id='anytime_td', side='yes'))
    db.flush()
    db.add(OddsTick(outcome_id='o', bookmaker_id='book', price_american=200,
                   captured_at=NOW, source_at=NOW, observed_at=NOW, effective_at=NOW,
                   provider='test', provider_record_id='o'))
    db.flush()
    boxes, teams, people = [], [], []
    for week in (1, 2, 3):
        kickoff = NOW-timedelta(days=(4-week)*7)
        observed = kickoff+timedelta(hours=5)
        boxes.append(history_row(week=week, team_id='a', home_team_id='a', away_team_id='b',
            provider='espn.complete_box', kickoff_utc=kickoff.isoformat(), observed_at=observed.isoformat(),
            carries=18, receptions=1, rush_td=1))
        team = {'game_id':f'g{week}', 'team_id':'a', 'opponent_id':'b',
            'kickoff_utc':kickoff.isoformat(), 'observed_at':observed.isoformat(),
            'source':'sportsdataverse_espn', 'rush_coverage':1., 'target_coverage':0.,
            'field_coverage':1., 'rush_field_coverage':1., 'target_field_coverage':1.,
            'identity_coverage':1., 'rushes':25., 'targets':20.,
            'inside5_carries':4., 'inside20_carries':8.}
        teams.append(team)
        people.append({**team, 'player_id':'p', 'carries':18., 'targets':None,
                       'inside5_carries':2., 'inside20_carries':5.})
    history = EvidenceHistory({'opportunity_games':teams, 'players':people})
    model = {**combined_model('fbs'), 'artifact_sha256':'c'*64,
             'validation':{'promotion_gate_passed':False}}
    # A fixture probability above the declared primary-card floor; the test
    # exercises wiring, not the quality of these illustrative coefficients.
    model['player_model']['intercept'] = 0.
    monkeypatch.setattr(replay, 'load_history', lambda *a, **k:boxes)
    monkeypatch.setattr(replay, 'load_combined_model', lambda *a, **k:model)
    monkeypatch.setattr(replay, 'load_replay_model', lambda *a, **k:model)
    monkeypatch.setattr(replay, 'requested_retrain', lambda *a, **k:None)
    monkeypatch.setattr(replay, 'context_for_game', lambda *a, **k:{'usable':True, 'home_implied_points':28, 'away_implied_points':21})
    monkeypatch.setattr('spe.models.player_td.desk_evidence.load_evidence', lambda *a, **k:history)
    monkeypatch.setattr('spe.desk.day_results.refresh_live_touchdowns', lambda *a, **k:None)
    board = replay.replay_day(db, '2026-11-15', league='fbs', now=NOW, checkpoint=True)
    assert not board['unavailable_games']
    row = board['rows'][0]
    assert row['team_id'] == 'a'
    assert row['decision']['version'] == 'scoring_case_v8'
    assert row['decision']['selection_kind'] == 'forecast_only'
    assert row['decision']['research_candidate']['player_id'] == row['player_id']
    assert row['decision']['selected']['evidence_tier'] == 'recent_verified'
    assert row['decision']['recommended_bet'] is None
    assert any('latest two team games' in f['text'] for f in row['decision']['selected']['evidence']['facts'])
    receipts = db.scalars(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%'))).all()
    assert len(receipts) == 1
    frozen = receipts[0].payload['candidates'][0]
    assert frozen['team_id'] == 'a'
    proof = frozen['desk_analysis']['features']['current_opportunity_evidence']
    assert [r['game_id'] for r in proof['games']] == ['g2', 'g3']
    audit = evaluate([receipts[0].payload], {}, now=NOW+timedelta(minutes=1))
    assert audit['accepted_latest_receipts'] == 1, audit['excluded_receipts']
    public = card_payload(board)['rows'][0]
    assert public['desk_analysis']['scouting_report']['customer']['structured_evidence']['measurements']
    assert public['decision']['selected']['stress_low'] is None
    assert public['decision']['most_likely']['player_id'] == 'p'
    # A checkpoint made by the old selector cannot delay a prospective update.
    old = db.get(BoardSnapshot, 'scorer-desk-v1:g')
    old.payload = {**old.payload, 'row':{**old.payload['row'], 'decision':{'version':'scoring_case_v6'}}}
    db.flush()
    updated = replay.replay_day(db, '2026-11-15', league='fbs', now=NOW+timedelta(minutes=1), checkpoint=True)
    assert updated['rows'][0]['decision']['version'] == 'scoring_case_v8'
