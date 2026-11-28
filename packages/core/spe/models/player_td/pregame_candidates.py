"""Freeze the candidate universe before kickoff for later honest evaluation."""
from copy import deepcopy
import hashlib
import json
from spe.db.base import as_utc
from spe.db.models import BoardSnapshot


def save_candidates(db, game, rows, selected, now, model_sha, challenger=None, *, simulation=None, simulation_config=None):
    now = as_utc(now)
    kick=as_utc(game.kickoff_utc)
    if now>=kick:
        return False
    key='td-pregame-candidates-v1:'+game.game_id
    old=db.get(BoardSnapshot,key)
    # Protect a newer concurrent capture from an older request.
    old_time=as_utc(old.payload.get('captured_at')) if old else None
    if old_time and old_time>=now:
        return False
    candidates=[]
    for row in rows:
        forecast=row.get('forecast') or {}
        if forecast.get('model_artifact_sha256') not in (None, model_sha):
            raise ValueError('Candidate model differs from its decision receipt')
        cutoff=as_utc(forecast.get('data_cutoff'))
        if cutoff and cutoff>now:
            raise ValueError('Candidate information cutoff is after its capture time')
        issued=as_utc(forecast.get('prediction_as_of'))
        if issued and issued>now:
            raise ValueError('Candidate prediction is after its capture time')
        analysis=row.get('desk_analysis') or {}
        context=analysis.get('current_context') or {}
        candidates.append(deepcopy({**{k:row.get(k) for k in ('game_id','league_id','player_id','player_name','team','team_id','opponent_id','position',
            'forecast','book_price','bookmaker','source_timestamp','price_source_at','selection_safety','challenger_forecast')},
            'forecast':{**forecast, 'model_artifact_sha256':model_sha},
            'desk_analysis':{'features':analysis.get('features'), 'combination':analysis.get('combination'),
                'scouting_inputs':analysis.get('scouting_inputs'), 'vacated_workload':analysis.get('vacated_workload'),
                'fitted_feature_names':analysis.get('fitted_feature_names'), 'simulation':analysis.get('simulation'),
                'probability_inference':analysis.get('probability_inference'),
                'current_context':{k:context.get(k) for k in ('availability','depth','weather','nflverse_context','personnel')}}}))
    decision = (selected or {}).get('decision') or {}
    policy_version = decision.get('version') or (selected or {}).get('selection_version')
    simulation_active = (simulation or {}).get('status') == 'active'
    config_hash = hashlib.sha256(json.dumps(simulation_config, sort_keys=True, separators=(',',':'), allow_nan=False).encode()).hexdigest() if simulation_active else None
    from spe.models.player_td.decision_evaluation import inference_chain
    inference = inference_chain(candidates)
    chain = {'base_model_sha256':model_sha, 'policy_version':policy_version, **inference,
             'simulation_version':(simulation or {}).get('version') if (simulation or {}).get('status') == 'active' else None,
             'simulation_status':(simulation or {}).get('status'),
             'simulation_config_sha256':config_hash,
             'simulation_calibration_sha256':((simulation or {}).get('calibration') or {}).get('sha256') if simulation_active else None}
    cutoffs = [as_utc((r.get('forecast') or {}).get('data_cutoff')) for r in rows]
    payload={'snapshot_version':'td_pregame_candidates_v2', 'sample_type':'prospective', 'prospective':True,
             'retrospective':False, 'league_id':game.league_id,
             'game_id':game.game_id,'kickoff_utc':kick.isoformat(),'captured_at':now.isoformat(),
             'data_cutoff':max(cutoffs).isoformat() if cutoffs and all(cutoffs) else None,
             'probability_chain':chain, 'policy_version':policy_version,
             'simulation_config':deepcopy(simulation_config) if simulation_active else None,
             'model_artifact_sha256':model_sha,'selected_player_id':selected.get('player_id') if selected else None,
             'market_context':deepcopy(rows[0].get('market_context')) if rows else None,
             'candidates':candidates,
             'selection_policy':deepcopy(selected.get('value_selection')) if selected else None,
             'decision':deepcopy(selected.get('decision')) if selected else None,
             'selected_scouting_report':deepcopy((selected.get('desk_analysis') or {}).get('scouting_report')) if selected else None,
             'challenger':deepcopy(challenger), 'simulation':deepcopy(simulation),
             'note':'Last saved candidate list before kickoff. Outcomes are excluded. Missing future participation is not automatically a loss.'}
    # Preserve every versioned issued decision independently of the refreshable latest
    # snapshot. Repeated calls with identical content cannot overwrite a receipt.
    if policy_version in {'scoring_case_v6', 'scoring_case_v7', 'scoring_case_v8'}:
        if not cutoffs or not all(cutoffs):
            raise ValueError('A versioned decision requires a cutoff for every candidate')
        completed=as_utc((simulation or {}).get('completed_at'))
        if completed and completed>now:
            raise ValueError('Simulation must finish before the decision is captured')
        if simulation_active and (not (simulation or {}).get('version') or not isinstance(simulation_config, dict)):
            raise ValueError('A simulated decision requires its exact configuration')
        receipt = {**deepcopy(payload), 'schema_version':'td_decision_receipt_v1',
                   'note':'Immutable pregame decision receipt; prices and evidence describe this capture only.'}
        receipt_id = hashlib.sha256(json.dumps(receipt, sort_keys=True, separators=(',',':'), allow_nan=False).encode()).hexdigest()
        receipt_key = 'td-decision-receipt-v1:' + receipt_id
        if db.get(BoardSnapshot, receipt_key) is None:
            db.add(BoardSnapshot(key=receipt_key, payload=receipt, updated_at=now))
    if old:
        old.payload=payload;old.updated_at=now
    else:
        db.add(BoardSnapshot(key=key,payload=payload,updated_at=now))
    return True
