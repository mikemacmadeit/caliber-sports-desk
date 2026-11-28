"""Changed inference is a separate probability chain, even with identical weights."""
from copy import deepcopy

import pytest
from sqlalchemy import select

from spe.db.models import BoardSnapshot
from spe.models.player_td.decision_evaluation import evaluate
from spe.models.player_td.pregame_candidates import save_candidates
from test_td_decision_evaluation import NOW, outcomes, receipt
from test_td_decision_integration import MODEL, frozen_rows, selected
from test_publication_pipeline import NOW as CAPTURE, seed


POLICY = 'training_center_missing_rich_v1'
POLICY_HASH = 'b' * 64


def declare(row, *, digest=POLICY_HASH, changed=True):
    diagnostic = {'version':POLICY, 'policy_sha256':digest,
                  'changed_inference':changed,
                  'validation_status':'unvalidated_missing_feature_inference' if changed
                                      else 'unchanged_observed_feature_inference'}
    row['forecast'].update(inference_policy_version=POLICY, inference_policy_sha256=digest,
                           probability_inference=deepcopy(diagnostic))
    row.setdefault('desk_analysis', {})['combination'] = {'inference_diagnostics':deepcopy(diagnostic)}


def declared_receipt():
    frozen = receipt()
    frozen['policy_version'] = frozen['decision']['version'] = 'scoring_case_v8'
    frozen['probability_chain'].update(policy_version='scoring_case_v8',
        inference_policy_version=POLICY, inference_policy_sha256=POLICY_HASH)
    for row in frozen['candidates']:
        declare(row)
    return frozen


def test_same_model_game_and_selector_do_not_pool_distinct_or_legacy_inference():
    legacy = receipt()
    legacy['policy_version'] = legacy['decision']['version'] = 'scoring_case_v8'
    legacy['probability_chain']['policy_version'] = 'scoring_case_v8'
    corrected = declared_receipt()
    corrected['captured_at'] = '2026-11-01T12:02:00+00:00'
    another = deepcopy(corrected)
    another['probability_chain']['inference_policy_sha256'] = 'c' * 64
    for row in another['candidates']:
        declare(row, digest='c' * 64)
    report = evaluate([legacy, corrected, another], outcomes(), now=NOW)
    assert report['accepted_latest_receipts'] == 3
    assert report['superseded_valid_receipts'] == 0
    assert len(report['groups']) == 3
    assert {group['probability_chain'].get('inference_policy_sha256') for group in report['groups']} == {
        None, POLICY_HASH, 'c' * 64}
    assert report['promotion_performed'] is False


@pytest.mark.parametrize('policy', ['scoring_case_v6', 'scoring_case_v7'])
def test_legacy_receipts_remain_readable_without_inventing_an_inference_identity(policy):
    frozen = receipt()
    frozen['policy_version'] = frozen['decision']['version'] = frozen['probability_chain']['policy_version'] = policy
    report = evaluate([frozen], outcomes(), now=NOW)
    assert report['accepted_latest_receipts'] == 1
    assert 'inference_policy_version' not in report['groups'][0]['probability_chain']


@pytest.mark.parametrize('mutation,reason', [
    ('partial_candidate', 'invalid_candidate_inference_policy'),
    ('invalid_hash', 'invalid_candidate_inference_policy'),
    ('missing_policy', 'missing_candidate_inference_policy'),
    ('mixed_candidates', 'mixed_candidate_inference_policies'),
    ('legacy_candidate', 'mixed_candidate_inference_policies'),
    ('diagnostic_tamper', 'candidate_inference_diagnostic_mismatch'),
    ('nested_diagnostic_tamper', 'candidate_inference_diagnostic_mismatch'),
    ('missing_diagnostic', 'missing_candidate_inference_diagnostic'),
    ('partial_chain', 'invalid_inference_probability_chain'),
    ('missing_chain', 'candidate_inference_chain_mismatch'),
    ('wrong_chain', 'candidate_inference_chain_mismatch'),
    ('different_model', 'candidate_model_hash_mismatch'),
])
def test_policy_identity_must_agree_across_chain_candidates_and_diagnostics(mutation, reason):
    frozen = declared_receipt()
    row = frozen['candidates'][1]
    forecast = row['forecast']
    chain = frozen['probability_chain']
    if mutation == 'partial_candidate':
        forecast.pop('inference_policy_sha256')
    elif mutation == 'invalid_hash':
        forecast['inference_policy_sha256'] = 'not-a-digest'
    elif mutation == 'missing_policy':
        forecast.pop('inference_policy_sha256')
        forecast.pop('inference_policy_version')
    elif mutation == 'mixed_candidates':
        declare(row, digest='c' * 64)
    elif mutation == 'legacy_candidate':
        for key in ('inference_policy_sha256', 'inference_policy_version', 'probability_inference'):
            forecast.pop(key)
        row.pop('desk_analysis')
    elif mutation == 'diagnostic_tamper':
        row['desk_analysis']['combination']['inference_diagnostics']['policy_sha256'] = 'c' * 64
    elif mutation == 'nested_diagnostic_tamper':
        forecast['probability_inference']['team'] = {'version':'another_policy', 'policy_sha256':POLICY_HASH}
    elif mutation == 'missing_diagnostic':
        forecast.pop('probability_inference')
        row.pop('desk_analysis')
    elif mutation == 'partial_chain':
        chain.pop('inference_policy_sha256')
    elif mutation == 'missing_chain':
        chain.pop('inference_policy_version')
        chain.pop('inference_policy_sha256')
    elif mutation == 'wrong_chain':
        chain['inference_policy_sha256'] = 'c' * 64
    else:
        forecast['model_artifact_sha256'] = 'c' * 64
    report = evaluate([frozen], outcomes(), now=NOW)
    assert report['accepted_latest_receipts'] == 0
    assert report['excluded_receipts'] == {reason:1}


def test_changed_diagnostics_cannot_masquerade_as_an_old_unspecified_receipt():
    frozen = receipt()
    frozen['candidates'][1]['forecast']['probability_inference'] = {'changed_inference':True}
    assert evaluate([frozen], outcomes(), now=NOW)['excluded_receipts'] == {
        'missing_candidate_inference_policy':1}


def test_writer_freezes_inference_identity_and_evaluator_reads_unchanged_source(db):
    game = seed(db)
    rows = frozen_rows()
    for row in rows:
        declare(row)
    choice = selected(rows)
    choice['decision']['version'] = 'scoring_case_v8'
    before = deepcopy(rows)
    assert save_candidates(db, game, rows, choice, CAPTURE, MODEL)
    db.flush()
    frozen = db.scalar(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%'))).payload
    assert frozen['probability_chain']['inference_policy_version'] == POLICY
    assert frozen['probability_chain']['inference_policy_sha256'] == POLICY_HASH
    assert evaluate([frozen], {}, now=CAPTURE)['accepted_latest_receipts'] == 1
    rows[0]['forecast']['probability_inference']['policy_sha256'] = 'd' * 64
    assert frozen['candidates'][0]['forecast'] == before[0]['forecast']


@pytest.mark.parametrize('mutation', ['mixed_policy', 'legacy_candidate', 'partial', 'diagnostic_only', 'model'])
def test_writer_rejects_inconsistent_universe_before_saving_any_receipt(db, mutation):
    game = seed(db)
    rows = frozen_rows()
    for row in rows:
        declare(row)
    if mutation == 'mixed_policy':
        declare(rows[1], digest='c' * 64)
    elif mutation == 'legacy_candidate':
        rows[1] = frozen_rows()[1]
    elif mutation == 'partial':
        rows[1]['forecast'].pop('inference_policy_version')
    elif mutation == 'diagnostic_only':
        rows[1]['forecast'].pop('inference_policy_version')
        rows[1]['forecast'].pop('inference_policy_sha256')
    else:
        rows[1]['forecast']['model_artifact_sha256'] = 'c' * 64
    choice = selected(rows)
    choice['decision']['version'] = 'scoring_case_v8'
    with pytest.raises(ValueError):
        save_candidates(db, game, rows, choice, CAPTURE, MODEL)
    assert db.scalar(select(BoardSnapshot).where(BoardSnapshot.key.like('td-decision-receipt-v1:%'))) is None
    assert db.get(BoardSnapshot, 'td-pregame-candidates-v1:g') is None
