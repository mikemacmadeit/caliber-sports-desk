from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from spe.db.models import BoardSnapshot, Bookmaker, InjuryEvent, Market, OddsTick, Outcome, Player, PublishedStat
from spe.models.player_td.decision_evaluation import evaluate
from spe.models.player_td.decision_quotes import fresh_offers
from spe.models.player_td.desk_replay import _decision_record, _refresh_card_grades, _withhold_current_absences
from spe.models.player_td.pregame_candidates import save_candidates
from spe.publishing.ledger import _scorer_rows
from test_publication_pipeline import NOW, seed


MODEL = 'a' * 64


def tick(price, book='book', **overrides):
    return SimpleNamespace(**{'tick_id':str(price), 'price_american':price, 'bookmaker_id':book,
        'captured_at':NOW, 'source_at':NOW, 'observed_at':NOW, 'is_live':False,
        'quality_status':'valid', **overrides})


def test_quote_comparison_excludes_stale_future_live_and_unobserved_prices():
    fresh = tick(250, 'fresh')
    quotes = [tick(300, 'stale', source_at=NOW-timedelta(hours=3)),
              tick(400, 'future', source_at=NOW+timedelta(seconds=1)),
              tick(500, 'live', is_live=True), tick(600, 'unknown', source_at=None),
              tick(700, 'late', observed_at=NOW+timedelta(seconds=1)), fresh]
    assert fresh_offers([('p', q) for q in quotes], NOW) == {'p':fresh}


def test_quote_uses_latest_book_update_before_comparing_books():
    old = tick(300, captured_at=NOW-timedelta(minutes=1), source_at=NOW-timedelta(minutes=1))
    updated = tick(200)
    other = tick(250, 'other')
    assert fresh_offers([('p', old), ('p', other), ('p', updated)], NOW)['p'] is other


def frozen_rows():
    return [{'game_id':'g', 'league_id':'nfl', 'player_id':pid, 'player_name':pid, 'position':'RB',
             'forecast':{'p_estimate':p, 'data_cutoff':NOW.isoformat(), 'prediction_as_of':NOW.isoformat(),
                         'model_artifact_sha256':MODEL},
             'book_price':price, 'bookmaker':'book', 'source_timestamp':NOW.isoformat(), 'price_source_at':NOW.isoformat()}
            for pid,p,price in [('p',.65,-200),('q',.45,160)]]


def selected(rows):
    favorite = {'player_id':'p', 'probability':.65}
    research = {'player_id':'q', 'probability':.45}
    return {**rows[1], 'decision':{'version':'scoring_case_v6', 'most_likely':favorite,
            'baseline_selected':favorite, 'research_candidate':research, 'recommended_bet':None, 'selected':research}}


@pytest.mark.parametrize('policy', ['scoring_case_v6', 'scoring_case_v7', 'scoring_case_v8'])
def test_refresh_preserves_issued_receipts_and_evaluator_accepts_exact_saved_chain(db, policy):
    game=seed(db)
    rows=frozen_rows()
    choice = selected(rows)
    choice['decision']['version'] = policy
    assert save_candidates(db, game, rows, choice, NOW, MODEL)
    db.flush()
    first=db.scalar(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%')))
    before=deepcopy(first.payload)
    rows[1]['book_price']=140
    assert save_candidates(db, game, rows, choice, NOW+timedelta(minutes=1), MODEL)
    db.flush()
    receipts=db.scalars(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%'))).all()
    assert len(receipts)==2 and first.payload==before
    assert before['candidates'][1]['book_price']==160
    assert db.get(BoardSnapshot,'td-pregame-candidates-v1:g').payload['candidates'][1]['book_price']==140
    report=evaluate([r.payload for r in receipts], {}, now=NOW+timedelta(minutes=2))
    assert report['accepted_latest_receipts']==1 and report['excluded_receipts']=={}
    assert not save_candidates(db, game, rows, selected(rows), game.kickoff_utc, MODEL)
    db.flush()
    assert len(db.scalars(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%'))).all())==2


@pytest.mark.parametrize('bad', ['wrong_model','future_cutoff','missing_cutoff','future_prediction'])
def test_receipt_refuses_wrong_model_and_information_timing(db, bad):
    game=seed(db); rows=frozen_rows()
    if bad=='wrong_model': rows[1]['forecast']['model_artifact_sha256']='b'*64
    elif bad=='future_cutoff': rows[1]['forecast']['data_cutoff']=(NOW+timedelta(seconds=1)).isoformat()
    elif bad=='missing_cutoff': rows[1]['forecast'].pop('data_cutoff')
    else: rows[1]['forecast']['prediction_as_of']=(NOW+timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError): save_candidates(db,game,rows,selected(rows),NOW,MODEL)
    assert db.scalar(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%'))) is None


def test_simulation_receipt_records_exact_configuration_and_cannot_precede_completion(db):
    game=seed(db);rows=frozen_rows()
    config={'version':'desk_gameflow_v1','draws':50000,'seed':7}
    run={'version':'desk_gameflow_v1','status':'active','completed_at':NOW.isoformat(),'model_artifact_sha256':MODEL,
         'information_cutoff':NOW.isoformat(),'calibration':{'sha256':'b'*64}}
    for r in rows:
        r['desk_analysis']={'simulation':{'status':'active','version':'desk_gameflow_v1'}}
    assert save_candidates(db,game,rows,selected(rows),NOW,MODEL,simulation=run,simulation_config=config)
    db.flush()
    receipt=db.scalar(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%'))).payload
    assert receipt['simulation_config']==config
    assert receipt['probability_chain']['simulation_calibration_sha256']=='b'*64
    assert evaluate([receipt],{},now=NOW)['accepted_latest_receipts']==1
    run['completed_at']=(NOW+timedelta(minutes=2)).isoformat()
    with pytest.raises(ValueError,match='finish before'):
        save_candidates(db,game,rows,selected(rows),NOW+timedelta(minutes=1),MODEL,simulation=run,simulation_config=config)


def card(game):
    choice={'player_id':'p','name':'Player','probability':.65,'stress_low':.60,'american':-150,
            'bookmaker':'book','bet_qualified':True,'qualification_blockers':[]}
    return {'rows':[{'game_id':game.game_id,'player_id':'p','league_id':'nfl','retrospective':False,
             'kickoff_utc':game.kickoff_utc.isoformat(),'game_status':game.status,
             'forecast':{'data_cutoff':NOW.isoformat()},
             'decision':{'version':'scoring_case_v6','selected':choice,'recommended_bet':choice,
                         'most_likely':choice,'research_candidate':choice,'baseline_selected':choice,
                         'value_candidate':{**choice,'bet_qualified':False,'price_supported':True}}}]}


@pytest.mark.parametrize('policy', ['scoring_case_v6', 'scoring_case_v7', 'scoring_case_v8'])
def test_favorite_recommendation_is_settled_once_and_research_never_adds_units(db, policy):
    game=seed(db); game.status='final'
    db.add(PublishedStat(key='g|p|anytime_td',game_id='g',player_id='p',market_id='anytime_td',
                         actual=1,source='espn.summary:test',observed_at=NOW))
    db.flush()
    payload=card(game)
    payload['rows'][0]['decision']['version'] = policy
    _refresh_card_grades(db,payload)
    rec=payload['decision_record']['recommended_bet']
    assert rec['settled_bets']==1 and rec['total_staked']==1
    assert rec['roi']==pytest.approx(2/3)
    for lane in ('most_likely','research_candidate','baseline_selected','value_candidate'):
        assert payload['decision_record'][lane]['hypothetical_unit_profit'] is None
    ledger=_scorer_rows(payload)
    assert len(ledger)==1 and ledger[0]['stake'] and ledger[0]['book_price']==-150
    payload['rows'][0]['decision']['recommended_bet']=None
    assert _scorer_rows(payload)==[]


def test_record_uses_settled_stake_voids_and_chronological_drawdown():
    rows=[]
    for i,(outcome,profit) in enumerate([('scored',1.5),('blank',-1),('void',None),('pending',None),('blank',-1)]):
        rows.append({'game_id':str(i),'kickoff_utc':(NOW+timedelta(days=i)).isoformat(),'retrospective':False,
                     'decision_results':{'recommended_bet':{'result':outcome,'hypothetical_unit_profit':profit,'bet_qualified':True}}})
    record=_decision_record(list(reversed(rows)))['recommended_bet']
    assert record['settled_bets']==3 and record['total_staked']==3
    assert record['hypothetical_unit_profit']==-.5 and record['roi']==pytest.approx(-.5/3)
    assert record['pending']==1 and record['void']==1 and record['max_drawdown']==2
    for row in rows: row['kickoff_utc']=NOW.isoformat()
    simultaneous=_decision_record(rows)['recommended_bet']
    assert simultaneous['max_drawdown']==.5  # No invented ordering within a kickoff block.


def market(db):
    db.add(Player(player_id='p',name='Player',position_group='RB',position='RB'))
    db.add(Market(market_id='anytime_td',market_type='player_yesno',stat='td',grading_rule='yes'))
    db.add(Bookmaker(bookmaker_id='book',name='Book'));db.flush()
    for side,price in [('yes',110),('no',500)]:
        db.add(Outcome(outcome_id=side,game_id='g',player_id='p',market_id='anytime_td',side=side));db.flush()
        db.add(OddsTick(outcome_id=side,bookmaker_id='book',price_american=price,captured_at=NOW,source_at=NOW,
                       observed_at=NOW,effective_at=NOW,provider='test',provider_record_id=side))
    db.flush()


def report(db,status,when,practice=None):
    db.add(InjuryEvent(game_id='g',player_id='p',designation=status,reported_at=when,practice_status=practice,
        observed_at=NOW,effective_at=when,provider='test',provider_record_id=status,source='test',confidence=1))
    db.flush()


def test_current_quote_is_response_only_and_never_uses_the_no_market(db):
    game=seed(db);market(db);report(db,'active',NOW)
    original=card(game);before=deepcopy(original)
    current=_withhold_current_absences(db,original,NOW)
    decision=current['rows'][0]['decision']
    assert decision['current_actionability']['status']=='available'
    assert decision['current_actionability']['current_price']==110
    assert decision['recommended_bet']['american']==-150 and original==before


def test_fresh_practice_note_cannot_refresh_an_old_active_designation(db):
    game=seed(db);market(db)
    report(db,'active',NOW-timedelta(days=2));report(db,'unknown',NOW,'full')
    action=_withhold_current_absences(db,card(game),NOW)['rows'][0]['decision']['current_actionability']
    assert action['status']=='unavailable'
    assert 'The availability report needs refreshing.' in action['reasons']


@pytest.mark.parametrize('designation', ['questionable', 'probable', 'uncertain'])
def test_new_unresolved_injury_withholds_saved_research_without_rewriting_receipt(db, designation):
    game=seed(db);market(db);report(db,designation,NOW)
    original=card(game)
    decision=original['rows'][0]['decision']
    decision.update(version='scoring_case_v7',selection_kind='research_candidate',recommended_bet=None)
    before=deepcopy(original)
    current=_withhold_current_absences(db,original,NOW)
    assert current['rows']==[]
    assert 'unresolved injury designation' in current['unavailable_games'][0]['reason']
    assert original==before


def test_unknown_status_can_remain_provisional_research_and_future_injury_is_not_used(db):
    game=seed(db);market(db);report(db,'questionable',NOW+timedelta(hours=1))
    original=card(game)
    original['rows'][0]['decision'].update(version='scoring_case_v7',recommended_bet=None)
    assert len(_withhold_current_absences(db,original,NOW)['rows'])==1


def test_current_price_withholds_recommendation_when_conservative_edge_disappears(db):
    game=seed(db);market(db);report(db,'active',NOW)
    quote=db.scalar(select(OddsTick).where(OddsTick.outcome_id=='yes'));quote.price_american=-300;db.flush()
    payload=_withhold_current_absences(db,card(game),NOW)
    action=payload['rows'][0]['decision']['current_actionability']
    assert action['status']=='unavailable' and action['current_price']==-300
    assert payload['rows'][0]['decision']['recommended_bet']['american']==-150


@pytest.mark.parametrize('status',['canceled','cancelled','postponed','in_progress','final','post'])
def test_game_status_cannot_leave_a_saved_recommendation_actionable(db,status):
    game=seed(db);game.status=status;market(db);report(db,'active',NOW)
    action=_withhold_current_absences(db,card(game),NOW)['rows'][0]['decision']['current_actionability']
    assert action['status']=='unavailable'
    assert 'This game is no longer available for a pregame recommendation.' in action['reasons']


def test_historical_replay_stays_research_even_with_an_approved_probability():
    from spe.models.player_td.scoring_decision import choose
    from test_td_scoring_paths import priced
    row=priced('player',.6,150,.5);row['retrospective']=True
    decision=choose([row])['decision']
    assert decision['recommended_bet'] is None
    assert any('historical replay' in r for r in decision['selected']['approval_blockers'])
