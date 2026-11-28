"""Distinct scorer forecasts, research cases and approved betting decisions.

Football evidence controls eligibility. It never adds a second matchup bonus to
the model probability. College editorial cases can use an explicitly unvalidated
point estimate; qualified bets still require approved conservative scenarios.
"""
from copy import deepcopy
import math

from spe.db.base import as_utc
from spe.models.player_td.scorer_eligibility import exclusions
from spe.models.player_td.scorer_value import quote_value, reference_quote

VERSION = 'scoring_case_v8'
COLLEGE_SHORT_PRICE = -200
COLLEGE_SHORT_PRICE_MIN_EDGE = .03
COLLEGE_PRIMARY_MAX_PRICE = 500
COLLEGE_PRIMARY_MIN_PROBABILITY = .35
COLLEGE_RETURN_MATERIALITY = .10


def _probability(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1


def _repeated_scoring_path(path):
    """Old snapshots omitted repetition counts; missing is not verification."""
    near = {'rush_5','rush_10','rush_20','rec_endzone','rec_redzone'}
    for item in path.get('paths', []):
        if item.get('recent_games', 0) < 2:
            continue
        if (item['path'] in near and item.get('player_sample', 0) >= 2
                and item.get('recent_share', 0) >= .10 and item.get('projected_opportunities', 0) >= .25):
            return True
        if (item['path'] == 'rec_deep' and item.get('player_sample', 0) >= 4
                and item.get('projected_opportunities', 0) >= 1 and item.get('opponent_position_sample', 0) >= 10
                and item.get('opponent_rate_ratio', 0) >= 1.1):
            return True
    return False


def _college_research_availability(row, availability):
    """Unknown playing status may be researched, but never treated as verified."""
    from spe.models.player_td.availability_status import normalize
    forecast = row.get('forecast') or {}
    context = (row.get('desk_analysis') or {}).get('current_context') or {}
    report = context.get('availability') or {}
    statuses = {normalize(report.get('status')), normalize(forecast.get('availability_status'))}
    if statuses & {'questionable', 'uncertain', 'probable'}:
        return list(dict.fromkeys(availability['reasons'] + ['The injury designation is unresolved']))
    unknown = {'unknown', 'unconfirmed', 'unavailable', 'not reported'}
    allow_unknown = normalize(report.get('status')) in unknown
    reasons = [reason for reason in availability['reasons']
               if not (allow_unknown and reason == 'Playing status is not confirmed')]
    cutoff = as_utc(forecast.get('data_cutoff'))
    for key in ('reported_at', 'observed_at'):
        timestamp = as_utc(report.get(key))
        if timestamp and cutoff and timestamp > cutoff:
            reasons.append('Availability information is later than the prediction cutoff')
    return list(dict.fromkeys(reasons))


def _minimum_price(probability):
    if probability is None:
        return None
    conservative = min(.999, max(.001, probability))
    return math.ceil((100 * (1-conservative) / conservative if conservative <= .5
                      else -100 * conservative / (1-conservative)) / 5) * 5


def _football_rank(case):
    """Declared evidence ordering, with no adjustment to scoring probability."""
    football = case['football_case']
    tier = {'recent_verified': 2, 'historical_supported': 1}.get(football.get('evidence_tier'), 0)
    matchup = bool(football.get('matchup_supported'))
    return tier, matchup


def evaluate(row):
    from spe.models.player_td.football_case import assess
    from spe.models.player_td.matchup_research import case_score
    from spe.models.player_td.scorer_readiness import readiness
    from spe.models.player_td.selection_evidence import build_evidence

    forecast = row['forecast']; p = forecast['p_estimate']
    college = row.get('league_id') == 'fbs'
    analysis = row.get('desk_analysis') or {}
    combination = analysis.get('combination') or {}
    path = combination.get('scoring_paths') or {}
    inference_sources = [combination.get('inference_diagnostics') or {},
                         forecast.get('probability_inference') or {},
                         analysis.get('probability_inference') or {}]
    inference = next((value for value in inference_sources if value), {})
    changed_inference = any(value.get('changed_inference') is True or
                            value.get('validation_status') == 'unvalidated_missing_feature_inference'
                            for value in inference_sources)
    context = analysis.get('current_context') or {}
    simulation = analysis.get('simulation') or {}
    quote = quote_value(row, require_source=True)
    valid_range = (all(_probability(path.get(k)) for k in ('probability_low', 'probability_high', 'baseline_probability'))
                   and path['probability_low'] <= path['probability_high'])
    # A previously approved artifact/range cannot validate a changed inference
    # policy merely because the model hash and old forecast flags still match.
    active = path.get('status') == 'active' and valid_range and not changed_inference
    if college:
        active = active and path.get('league_id') == 'fbs' and path.get('calibration_gate_passed') is True
    low = min(p, path['probability_low'], path['baseline_probability']) if active else None
    high = max(p, path['probability_high'], path['baseline_probability']) if active else None
    football = assess(row)
    research = ({'score':None, 'supported':football['supported'],
                 'advantages':['opponent_channel_benchmark'] if football.get('matchup_supported') else [],
                 'evidence_tier':football.get('evidence_tier'),
                 'note':'College evidence tier, verified matchup and quoted point-estimate return order research cases; probability is unchanged.'}
                if college else case_score(row, football))
    blockers = exclusions(row)
    caution = list(football['cautions'])
    if simulation.get('status') == 'unavailable':
        caution.append('Game-flow simulation unavailable; using the original model estimate')
    weekly = simulation.get('weekly_context') or {}
    caution.extend(weekly.get('role_flags', []))
    if weekly.get('weather_status') == 'sensitivity_active':
        caution.append('Outdoor weather stress test is included in the range; its effect is not yet fitted')
    cutoff = as_utc(forecast.get('data_cutoff'))
    availability = readiness(row, cutoff) if cutoff else {'status':'provisional', 'reasons':['Prediction information cutoff is unavailable']}
    football_blockers = list(blockers)
    if not football['supported']:
        football_blockers.extend(football['missing'] or ['A repeated scoring role is not established'])
    elif not college and not _repeated_scoring_path(path):
        football_blockers.append('The scoring-path data do not verify repeated opportunities across two recent team games')
    availability_blockers = list(availability['reasons'])
    research_availability = _college_research_availability(row, availability) if college else availability_blockers
    probability_blockers = []
    if changed_inference:
        probability_blockers.append('The changed missing-feature inference policy has not passed probability validation')
    if not active:
        probability_blockers.append('A validated FBS scoring scenario range is unavailable' if college
                                    else 'A valid measured scoring-path scenario range is unavailable')
    if college and football.get('evidence_tier') != 'recent_verified':
        probability_blockers.append('Bet qualification requires verified scoring-area opportunities in two recent team games')
    price_blockers = []
    if not quote:
        bookmaker = row.get('bookmaker')
        price_blockers.append('The saved quote does not identify a bookmaker' if not isinstance(bookmaker, str) or not bookmaker.strip()
            else 'No verified quote within two hours of the prediction cutoff')
    conservative_return = low * quote['decimal'] - 1 if quote and low is not None else None
    research_basis = 'point_estimate' if college and not active else 'conservative_scenario'
    research_return = quote['expected_return'] if quote and research_basis == 'point_estimate' else conservative_return
    if research_return is not None and research_return <= 0:
        price_blockers.append('The saved price does not beat the unvalidated point estimate' if research_basis == 'point_estimate'
                              else 'The saved price does not beat the conservative scoring estimate')
    if college and quote and row['book_price'] <= COLLEGE_SHORT_PRICE and quote['model_edge'] < COLLEGE_SHORT_PRICE_MIN_EDGE - 1e-12:
        price_blockers.append('At -200 or shorter, the model edge is below the declared three-point research minimum')
    primary_blockers = []
    if college and quote and row['book_price'] > COLLEGE_PRIMARY_MAX_PRICE:
        primary_blockers.append('Prices longer than +500 are outside the declared primary college research policy')
    if college and research_basis == 'point_estimate' and p < COLLEGE_PRIMARY_MIN_PROBABILITY:
        primary_blockers.append('An unvalidated scoring estimate below 35% is outside the declared primary college research policy')
    price_supported = bool(quote and research_return is not None and not blockers and not price_blockers
                           and (not college or (football['supported'] and not research_availability)))
    evidence_blockers = list(dict.fromkeys(football_blockers + research_availability + price_blockers + primary_blockers
                                          + ([] if college else probability_blockers)))
    approval_blockers = []
    if changed_inference:
        approval_blockers.append('Approval of the previous model does not approve the changed missing-feature inference policy')
    if row.get('retrospective') is True or forecast.get('retrospective') is True:
        approval_blockers.append('A historical replay cannot be a current betting recommendation')
    if forecast.get('model_gate_passed') is not True or 'model_failed_validation' in (row.get('selection_safety') or {}).get('blockers', []):
        approval_blockers.append('The model has not passed the required validation gate')
    if forecast.get('research_only') is not False:
        approval_blockers.append('The forecast is designated for research only')
    if forecast.get('play_enabled') is not True:
        approval_blockers.append('Betting recommendations are not enabled for this forecast')
    if simulation.get('status') == 'active' and forecast.get('simulation_gate_passed') is not True:
        approval_blockers.append('The model and simulation together have not passed the recommendation gate')
    bet_price_blockers = (['The saved price does not beat the conservative scoring estimate']
                          if conservative_return is not None and conservative_return <= 0 else [])
    qualification_blockers = list(dict.fromkeys(evidence_blockers + availability_blockers + probability_blockers
                                               + bet_price_blockers + approval_blockers))
    minimum = _minimum_price(low)
    evidence = build_evidence(row, football)
    scenario_risk = [f"The conservative workload scenario lowers the scoring estimate from {p:.0%} to {low:.0%}."] if low is not None and low < p else []
    if college and research_basis == 'point_estimate':
        caution.append('Price comparison uses the unchanged point estimate; a validated college uncertainty range and betting edge are not established')
    main_risk = (evidence_blockers or caution or (['The probability model still requires validation before this can be a betting recommendation.'] if approval_blockers else []) or scenario_risk
                 or ['Even a supported scoring role can finish without a touchdown.'])[0]
    return {'player_id':row['player_id'], 'name':row['player_name'], 'team':row['team'], 'position':row.get('position'),
        'probability':p, 'stress_low':low, 'stress_high':high, 'american':row.get('book_price'),
        'bookmaker':row.get('bookmaker'), 'source_at':row.get('price_source_at') or row.get('source_timestamp'),
        'break_even':quote['break_even'] if quote else None, 'model_edge':quote['model_edge'] if quote else None,
        'expected_return':quote['expected_return'] if quote else None, 'conservative_expected_return':conservative_return,
        'stress_edge':low-quote['break_even'] if quote and low is not None else None,
        'price_supported':price_supported, 'bet_qualified':not qualification_blockers, 'research_eligible':not evidence_blockers,
        'qualification_blockers':qualification_blockers, 'research_blockers':evidence_blockers, 'approval_blockers':approval_blockers,
        'football_blockers':list(dict.fromkeys(football_blockers)), 'price_blockers':price_blockers,
        'primary_research_blockers':primary_blockers,
        'availability_blockers':availability_blockers, 'probability_blockers':probability_blockers,
        'league_id':row.get('league_id'), 'research_basis':research_basis, 'research_expected_return':research_return,
        'research_provisional':college and bool(availability_blockers), 'evidence_tier':football.get('evidence_tier'),
        'football_case':football, 'research_rank':research, 'research':path.get('research'),
        'inference_diagnostics':deepcopy(inference) if inference else None,
        'reference_quote':reference_quote(row), 'minimum_american':minimum,
        'readiness':availability, 'evidence':evidence, 'main_risk':main_risk,
        'eligibility_inputs':{'features':{k:analysis.get('features',{}).get(k)
            for k in ('recent_measured_opportunity_games','recent_measured_touches','role_complete_boxes','role_recent_appearance_rate')
            if k in analysis.get('features',{})},
            'current_context':{k:context.get(k) for k in ('availability','depth') if context.get(k)}},
        **({'simulation':simulation} if simulation else {}),
        'cautions':list(dict.fromkeys(caution+availability['reasons'])), 'blockers':blockers,
        'price_status':('unvalidated_point_value' if research_basis == 'point_estimate' else 'conditional_value') if price_supported else 'no_supported_value' if quote else 'no_fresh_price',
        'uncertainty_note':('Range spans declared role scenarios and component disagreement; it is not a confidence interval.' if active else
                            'No validated scenario range is available; the point estimate is not a conservative bound.')}


def _measured(row):
    path = ((row.get('desk_analysis') or {}).get('combination') or {}).get('scoring_paths') or {}
    return path.get('status') in ('active', 'research_only')


def _value_rank(case):
    if case.get('league_id') == 'fbs':
        return (*_football_rank(case), case['research_expected_return'],
                case['evidence'].get('measured_games', 0), case['probability'], case['player_id'])
    return (case['conservative_expected_return'], case['evidence']['measured_games'], case['probability'], case['player_id'])


def _bet_rank(case):
    return (case['conservative_expected_return'], case['evidence']['measured_games'], case['probability'], case['player_id'])


def _research_pick(cases):
    if not cases:
        return None
    if not all(case.get('league_id') == 'fbs' for case in cases):
        return max(cases, key=_value_rank)
    best_support = max(_football_rank(case) for case in cases)
    comparable = [case for case in cases if _football_rank(case) == best_support]
    best_return = max(case['research_expected_return'] for case in comparable)
    similar_prices = [case for case in comparable
                      if best_return-case['research_expected_return'] < COLLEGE_RETURN_MATERIALITY-1e-12]
    # Equality at the materiality threshold gives the better price its chance;
    # the preference is declared editorial policy, not a fitted profit rule.
    return max(similar_prices, key=lambda case:(case['probability'], case['research_expected_return'],
                                               case['evidence'].get('measured_games', 0), case['player_id']))


def _comparison(selected, other, kind):
    if not other:
        return None
    if kind in ('recommended_bet', 'research_candidate'):
        if other['research_blockers']:
            reason = other['research_blockers'][0]
            text = f"{selected['name']} has a supported football case and a qualifying saved price for research. {other['name']} does not: {reason.rstrip('.').lower()}."
        elif kind == 'recommended_bet' and other['qualification_blockers']:
            reason = other['qualification_blockers'][0]
            text = f"{selected['name']} passes the recommendation checks; {other['name']} remains a research case."
        elif kind == 'research_candidate' and selected.get('league_id') == 'fbs':
            selected_strength, other_strength = _football_rank(selected), _football_rank(other)
            if selected_strength[0] > other_strength[0]:
                reason = 'better_current_scoring_area_evidence'
                text = (f"{selected['name']} has verified scoring-area work in two recent team games; "
                        f"{other['name']}'s research case does not establish that repeated recent scoring-area role.")
            elif selected_strength[1] > other_strength[1]:
                reason = 'supported_opponent_matchup'
                text = f"{selected['name']} has a measured opponent advantage against a stated benchmark; that advantage is not established for {other['name']}."
            elif (selected['probability'] > other['probability']
                  and selected['research_expected_return'] <= other['research_expected_return']
                  and other['research_expected_return']-selected['research_expected_return'] < COLLEGE_RETURN_MATERIALITY-1e-12):
                reason = 'higher_probability_small_price_difference'
                text = (f"Both players have the same level of measured role and matchup support. {selected['name']} keeps the lead "
                        f"because the other price improves estimated return by less than the declared {COLLEGE_RETURN_MATERIALITY:.2f}-unit research threshold, "
                        'while giving up scoring probability.')
            else:
                reason = 'point_estimate_return_comparison' if selected['research_basis'] == 'point_estimate' else 'conservative_expected_return_comparison'
                text = f"Both players have the same level of measured role and matchup support; the saved price comparison favors {selected['name']}."
            own_return, other_return = selected['research_expected_return'], other['research_expected_return']
            own_basis = 'unvalidated point estimate' if selected['research_basis'] == 'point_estimate' else 'conservative scenario'
            other_basis = 'unvalidated point estimate' if other['research_basis'] == 'point_estimate' else 'conservative scenario'
            text += (f" {selected['name']}'s {own_basis} implies {own_return:+.3f} net units per unit risked; "
                     f"{other['name']}'s {other_basis} implies {other_return:+.3f}. These estimates do not establish a betting edge.")
        else:
            reason = 'conservative_expected_return_comparison'
            text = (f"At the saved prices, the conservative scenario implies {selected['conservative_expected_return']:+.3f} net units per unit risked for {selected['name']}, "
                    f"versus {other['conservative_expected_return']:+.3f} for {other['name']}. These are model estimates, not realized returns.")
        text += f" Their scoring estimates are {selected['probability']:.0%} and {other['probability']:.0%}, respectively."
        if selected.get('research_provisional'):
            text += ' Playing status is unconfirmed, so this research choice is provisional.'
    else:
        reason = 'baseline_retained_without_approved_bet'
        text = (f"{selected['name']} remains the original eligible scorer forecast ({selected['probability']:.0%}, "
                f"versus {other['probability']:.0%} for {other['name']}). The role-and-price research rule has not "
                'demonstrated an improvement on untouched pregame decisions, so it cannot replace this forecast. '
                'An unattractive price means no bet; it does not establish that another player is a better pick.')
    return {'player_id':other['player_id'], 'name':other['name'], 'reason':reason, 'text':text}


def choose(rows):
    eligible = [r for r in rows if not exclusions(r) and _probability(r['forecast']['p_estimate'])]
    if not eligible:
        return None
    by_id = {r['player_id']:r for r in eligible}
    cases = {r['player_id']:evaluate(r) for r in eligible}
    probability_rank = lambda c:(c['probability'], c['player_id'])
    most_likely = max(cases.values(), key=probability_rank)
    role_cases = [c for c in cases.values() if c['football_case']['supported']]
    college_game = all(case.get('league_id') == 'fbs' for case in cases.values())
    baseline = most_likely if college_game else max(role_cases or list(cases.values()), key=probability_rank)
    research_pool = sorted((c for c in cases.values() if c['research_eligible']), key=_value_rank, reverse=True)
    approved_pool = sorted((c for c in research_pool if c['bet_qualified']), key=_bet_rank, reverse=True)
    recommended = approved_pool[0] if approved_pool else None
    research = _research_pick(research_pool)
    # Research ranking and a production decision are different policies. A
    # larger return from an unvalidated point estimate is not evidence that
    # replacing the original scorer improves the card. Preserve the eligible
    # baseline unless a candidate passes every existing betting approval gate.
    selected = recommended or baseline
    kind = 'recommended_bet' if recommended else 'forecast_only'
    research_runner = _research_pick([c for c in research_pool
                                     if research and c['player_id'] != research['player_id']])
    research_comparison = _comparison(research, research_runner, 'research_candidate') if research else None
    research_favorite_comparison = (_comparison(research, most_likely, 'research_candidate')
                                   if research and research['player_id'] != most_likely['player_id'] else None)
    if research:
        research = {**research, 'comparison':research_comparison,
                    'most_likely_comparison':research_favorite_comparison}
    remaining_research = [c for c in research_pool if c['player_id'] != selected['player_id']]
    if recommended:
        runner = next((c for c in approved_pool if c['player_id'] != selected['player_id']), None)
    elif research:
        # The challenger remains visible beside the retained forecast. This
        # does not promote the research ranking to the production main card.
        runner = _research_pick(remaining_research)
    else:
        runner = max((c for c in cases.values() if c['player_id'] != selected['player_id']), key=probability_rank, default=None)
    if runner is None:
        runner = _research_pick(remaining_research)
    if runner is None:
        runner = max((c for c in cases.values() if c['player_id'] != selected['player_id']), key=probability_rank, default=None)
    comparison = _comparison(selected, runner, kind)
    most_likely_comparison = (_comparison(selected, most_likely, kind)
                              if selected['player_id'] != most_likely['player_id'] else None)
    selected = {**selected, 'comparison':comparison, 'most_likely_comparison':most_likely_comparison}
    remaining = [c for c in role_cases if c['player_id'] != selected['player_id']]
    robust = [c for c in remaining if c['research_eligible']]
    alternate = _research_pick(robust) if robust else max(remaining, key=probability_rank, default=None)
    alternative_basis = 'research_and_price' if robust else 'football_research'
    if alternate is None and not any(_measured(r) for r in eligible):
        alternate = max((c for c in cases.values() if c['player_id'] != selected['player_id']), key=probability_rank, default=None)
        alternative_basis = 'next_scoring_chance'
    if alternate:
        alternate = deepcopy(alternate)
        alternate.update(bet_qualified=False, research_selected=alternative_basis != 'next_scoring_chance', alternative_basis=alternative_basis)
        if not alternate['qualification_blockers']:
            alternate['qualification_blockers'] = ['Only the selected recommendation is counted as a bet']
        if alternative_basis == 'next_scoring_chance':
            alternate['cautions'].append('Next-highest eligible scoring estimate; a distinct matchup advantage has not been established')
    no_bet = None if recommended else 'No approved bet: '+'; '.join(selected['qualification_blockers'])+'.'
    reason = ('The supported scoring role and verified availability meet a fresh saved price with the highest conservative expected return among approved candidates.' if recommended else
              'The original eligible scorer forecast remains the main card. The role-and-price research rule has not demonstrated an improvement on untouched pregame decisions. '
              'A price rejection means no bet; it does not justify substituting a different player, and no bet is recommended.')
    if not recommended and research and research['player_id'] != selected['player_id']:
        reason += f" {research['name']} remains a separate research challenger, not a promoted main pick."
    if research and research['player_id'] == selected['player_id'] == most_likely['player_id']:
        reason += ' The highest-probability scorer also leads this research comparison.'
    decision = {'version':VERSION, 'status':'recommended_bet' if recommended else 'research_only' if research else 'pass',
        'selection_kind':kind, 'reason':reason, 'no_bet_reason':no_bet,
        'most_likely':most_likely, 'baseline_selected':baseline, 'recommended_bet':recommended,
        'baseline_policy':'original_v6_college_forecast' if college_game else 'original_role_supported_forecast',
        'research_candidate':research, 'selected':selected, 'runner_up':runner, 'comparison':comparison,
        'research_runner_up':research_runner, 'research_comparison':research_comparison,
        'headline_policy':{'version':'approved_bet_else_original_forecast_v1',
            'status':'approved_bet' if recommended else 'baseline_retained',
            'research_promotion_allowed':False,
            'note':'Research stays separate until the probability estimates and selection rule demonstrate improvement on untouched pregame decisions. Existing betting approval gates remain required.'},
        'most_likely_comparison':most_likely_comparison,
        'value_candidate':alternate, 'eligible_candidates':len(eligible),
        'price_supported_candidates':sum(c['price_supported'] for c in cases.values()), 'qualified_candidates':len(approved_pool),
        'alternative_status':'research_only' if alternate else 'no_supported_alternative',
        'alternative_note':'A separate research comparison; only the recommended-bet lane enters betting returns.' if alternate else 'No distinct candidate has enough measured scoring-role evidence.',
        'excluded_candidates':[{'player_id':r.get('player_id'),'name':r.get('player_name'),'reasons':exclusions(r)} for r in rows if exclusions(r)],
        'alternatives':sorted(cases.values(), key=probability_rank, reverse=True),
        'primary_research_policy':({'maximum_american':COLLEGE_PRIMARY_MAX_PRICE,
            'minimum_unvalidated_probability':COLLEGE_PRIMARY_MIN_PROBABILITY,
            'short_price_threshold':COLLEGE_SHORT_PRICE, 'minimum_short_price_edge':COLLEGE_SHORT_PRICE_MIN_EDGE,
            'same_support_return_materiality':COLLEGE_RETURN_MATERIALITY,
            'note':'Declared research challenger preferences, not main-card promotion rules, fitted probability adjustments or validated optimal betting thresholds.'} if college_game else None),
        'policy':'Require a repeated scoring role, current verified availability, a fresh saved quote, positive conservative expected return and approval of the exact probability model before recommending a bet. Rank qualifying bets by conservative expected return. Without an approved bet, preserve the original eligible scorer forecast and show research challengers separately. A rejected price means no bet, not automatic player substitution. College research requires substantial measured work, a price of +500 or shorter, and at least 35% probability when using an unvalidated estimate. Rank by current-versus-historical scoring-area evidence and verified matchup advantage; within equal support prefer the higher scoring chance unless the price improves estimated return by at least 0.10 net units per unit risked. At -200 or shorter require at least three percentage points of model edge. These are declared editorial preferences, not validated optimal thresholds. Unknown availability leaves research provisional. Keep the true most likely scorer separate; never add editorial bonuses to probability.',
        'validation_note':'Scenario ranges are not confidence intervals. A qualifying estimate does not establish future profitability. Original pregame forecasts remain separate.'}
    from spe.models.player_td.customer_explanation import build
    if alternate:
        alternate['customer'] = build({**by_id[alternate['player_id']], 'explanation_role':'value_alternative',
            'decision':{**decision, 'selected':alternate, 'selection_kind':'research_candidate',
                'comparison':None}})
        # An alternative did not win the main selection. Preserve the actual
        # winner's reasoning instead of reversing it into an unsupported claim.
        main_choice = _comparison(selected, alternate, kind)
        alternate['customer']['comparison'] = {
            'heading':f"Why {selected['name']} remains the main choice",
            'text':main_choice['text']}
    chosen = by_id[selected['player_id']]
    return {**chosen, 'replay_selection':'scoring_case', 'selection_version':VERSION,
        'selection_reason':reason, 'selection_warnings':selected['cautions'], 'decision':decision,
        'best_candidate_probability':most_likely['probability']}
