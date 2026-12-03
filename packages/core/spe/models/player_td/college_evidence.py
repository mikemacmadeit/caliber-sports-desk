"""College football facts for editorial selection, independent of model scores.

Legacy frozen cards retain useful workload and measured PBP averages. They do
not retain the identities of every source game, so their historical averages
must never be promoted into proof of a repeated latest-two-game scoring role.
"""
import math

from spe.db.base import as_utc


# Declared main-card editorial coverage requirements, not fitted conversion
# rates or probability bonuses. Low-volume facts remain visible as background.
COVERAGE_RULES = {
    'latest_team_games': 2, 'minimum_carries_per_game': 6.,
    'minimum_targets_per_game': 4., 'minimum_receptions_per_game': 3.,
    'minimum_inside5_carries_per_game': .5,
    'minimum_inside20_carries_per_game': 1.,
    'minimum_scoring_area_targets_per_game': 1.,
    'minimum_historical_measured_games': 2,
    'favorable_epa_allowed_percentile': .75,
}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _nonnegative(value):
    return float(value) if _number(value) and value >= 0 else None


def _time(value):
    try:
        return as_utc(value) if value else None
    except (ValueError, TypeError, AttributeError):
        return None


def _valid_games(detail, row):
    """Rich recent proof requires two distinct, identified, pre-cutoff games."""
    games = detail.get('games') or []
    cutoff = _time((row.get('forecast') or {}).get('data_cutoff') or detail.get('cutoff'))
    if len(games) != 2 or len({g.get('game_id') for g in games}) != 2 or not cutoff:
        return []
    if detail.get('player_id') not in (None, row.get('player_id')):
        return []
    if detail.get('team_id') not in (None, row.get('team_id')):
        return []
    for game in games:
        kick, observed = _time(game.get('kickoff_utc')), _time(game.get('observed_at'))
        player_observed = _time(game.get('player_observed_at'))
        if (not game.get('game_id') or not game.get('source') or not kick or not observed
                or kick >= cutoff or observed > cutoff or (player_observed and player_observed > cutoff)
                or game.get('recovered_after_cutoff')):
            return []
    # Match the existing 21-day recent-role freshness window; this is a
    # coverage rule, not a fitted probability coefficient.
    if (cutoff-max(_time(g['kickoff_utc']) for g in games)).days > 21:
        return []
    return games


def assess_college(row):
    analysis = row.get('desk_analysis') or {}
    f = analysis.get('features') or {}
    detail = f.get('current_opportunity_evidence') or {}
    games = _valid_games(detail, row)
    reasons, cautions, missing, facts = [], [], [], []
    snapshot = (row.get('forecast') or {}).get('data_cutoff')
    cutoff = _time(snapshot)
    role_detail = f.get('recent_role_evidence') or {}
    role_records = role_detail.get('games') or []
    invalid_role_provenance = bool(
        role_detail.get('player_id') not in (None, row.get('player_id'))
        or role_detail.get('team_id') not in (None, row.get('team_id'))
        or (cutoff and any(
            (_time(g.get('kickoff_utc')) and _time(g['kickoff_utc']) >= cutoff)
            or (_time(g.get('observed_at')) and _time(g['observed_at']) > cutoff)
            for g in role_records)))

    def add(kind, text, source, window, metric, value, unit, **provenance):
        reasons.append({'kind': kind, 'text': text, 'source': source, 'window': window})
        facts.append({'metric': metric, 'value': value, 'unit': unit,
                      'source': source, 'window': window, 'snapshot_cutoff': snapshot, **provenance})

    work = {'rush': None, 'target': None}
    work_units = {'rush': 'carries', 'target': 'targets'}
    complete_boxes = (f.get('recent_role_observation_games') == 2
                      and f.get('role_complete_boxes') == 2
                      and f.get('role_recent_appearance_rate') == 1
                      and not invalid_role_provenance)
    stale = _number(f.get('days_since_appearance')) and f['days_since_appearance'] > 21
    for kind, metric, label in (('rush', 'carries', 'carries'), ('target', 'targets', 'targets')):
        channels = [g.get('channels', {}).get(kind, {}) for g in games]
        if len(channels) == 2 and all(c.get('known') is True and _nonnegative(c.get('opportunities')) is not None for c in channels):
            value = sum(c['opportunities'] for c in channels)/2
            if value > 0:
                work[kind] = value
                add('current_role', f"Averaged {value:.1f} measured {label} per game across the latest two team games.",
                    'SportsDataverse ESPN play-by-play', 'latest two team games',
                    'recent_'+metric, value, 'per game', game_ids=[g['game_id'] for g in games],
                    observations=[{'game_id': g['game_id'], 'source': g['source'],
                                   'observed_at': g['observed_at']} for g in games])
            continue
        # Legacy current flags came from the same exact-two-team-game join.
        # They support current work but cannot establish repeated goal-line use.
        value = _nonnegative(f.get('current_'+metric))
        if f.get('current_'+kind+'_known') == 1 and value and not stale and not detail.get('games'):
            work[kind] = value
            add('current_role', f"Saved play-by-play features show {value:.1f} {label} per game across the latest two team games.",
                'saved pregame play-by-play features', 'latest two team games',
                'current_'+metric, value, 'per game', provenance='aggregate_snapshot')
            continue
        box_metric = 'carries' if kind == 'rush' else 'receptions'
        value = _nonnegative(f.get('role_'+box_metric))
        if complete_boxes and value and not stale:
            work[kind] = value
            work_units[kind] = box_metric
            add('current_role', f"Averaged {value:.1f} {box_metric} per game across two complete recent team box scores.",
                'saved pregame box-score features', 'latest two team games',
                'role_'+box_metric, value, 'per game', provenance='aggregate_snapshot',
                game_records=(f.get('recent_role_evidence') or {}).get('games', []))
    current_role = any(value is not None and value > 0 for value in work.values())
    substantive_work = {kind: value is not None and value >= COVERAGE_RULES['minimum_'+work_units[kind]+'_per_game']
                        for kind, value in work.items()}
    substantive_role = any(substantive_work.values())
    if not current_role:
        missing.append('A current offensive role is not supported by two complete recent team games.')
    elif not substantive_role:
        missing.append('Recorded workload is below the declared main-card minimum: six carries, four measured targets, or three receptions per game across the latest two team games.')
    if stale:
        missing.append('The latest recorded player appearance is more than 21 days old.')
    if invalid_role_provenance:
        cautions.append('Saved box-score provenance is inconsistent with this player, team, or prediction cutoff; it cannot establish current workload.')

    recent_route = False
    historical_route = False
    measured_games = 0
    for kind, metric, distances in (('rush', 'carries', (5, 20)), ('target', 'targets', (20, 5))):
        if not work[kind]:
            continue
        channels = [g.get('channels', {}).get(kind, {}) for g in games]
        recent_known = len(channels) == 2 and all(c.get('known') is True for c in channels)
        if recent_known:
            measured_games = max(measured_games, 2)
            found = False
            for distance in distances:
                key = 'inside'+str(distance)
                values = [_nonnegative(c.get(key)) for c in channels]
                if any(v is None for v in values) or sum(values) <= 0:
                    continue
                repetitions = sum(v > 0 for v in values)
                minimum = (COVERAGE_RULES[f'minimum_inside{distance}_carries_per_game'] if kind == 'rush'
                           else COVERAGE_RULES['minimum_scoring_area_targets_per_game'])
                material = sum(values)/2 >= minimum and substantive_work[kind]
                totals = [_nonnegative(c.get('team_'+key)) for c in channels]
                denominator = sum(totals) if all(v is not None for v in totals) else None
                share = sum(values)/denominator if denominator and sum(values) <= denominator else None
                label = f"carries inside the {distance}" if kind == 'rush' else f"targets on plays starting inside the {distance}"
                text = f"Recorded {sum(values):g} {label} across the latest two team games, appearing in {repetitions} of those games."
                if share is not None:
                    text += f" That was {share:.0%} of the team's measured opportunities of this type."
                add('scoring_area', text, 'SportsDataverse ESPN play-by-play', 'latest two team games',
                    key+'_'+metric, sum(values), 'opportunities', game_ids=[g['game_id'] for g in games],
                    games_with_opportunities=repetitions, team_opportunities=denominator, team_share=share,
                    observations=[{'game_id': g['game_id'], 'source': g['source'], 'observed_at': g['observed_at'],
                                   'opportunities': v} for g, v in zip(games, values)])
                recent_route |= repetitions == 2 and material
                historical_route |= material
                if repetitions < 2:
                    cautions.append('Recent scoring-area work was concentrated in one game; a repeated two-game role is not established.')
                if share is None:
                    cautions.append('The team scoring-area denominator is missing or zero; a goal-line share is not claimed.')
                found = True
                if material:
                    break
                cautions.append('Measured scoring-area work is present but does not meet the declared volume requirements for a main-card case.')
            if not found:
                cautions.append(f"The latest two measured games show no scoring-area {'carries' if kind == 'rush' else 'targets'}; older averages do not establish a current scoring-area role.")
            # Explicit recent zeros take precedence over an older positive mean.
            continue
        sample = _nonnegative(f.get(kind+'_pbp_games'))
        total = _nonnegative(f.get('free_'+metric))
        if f.get(kind+'_pbp_known') != 1 or sample is None or not 2 <= sample <= 6 or not total:
            continue
        for distance in distances:
            key = f'free_inside{distance}_{metric}'
            value = _nonnegative(f.get(key))
            if value is None or value <= 0 or value > total:
                continue
            label = f"carries inside the {distance}" if kind == 'rush' else f"targets on plays starting inside the {distance}"
            minimum = (COVERAGE_RULES[f'minimum_inside{distance}_carries_per_game'] if kind == 'rush'
                       else COVERAGE_RULES['minimum_scoring_area_targets_per_game'])
            add('scoring_area', f"The saved, recency-weighted play-by-play sample averages {value:.1f} {label} per game across {int(sample)} measured games.",
                'saved SportsDataverse ESPN play-by-play features',
                'up to six prior player appearances; exact game identities not retained in this aggregate',
                key, value, 'weighted per game', measured_games=int(sample),
                provenance='aggregate_snapshot', repetition_verified=False)
            material = value >= minimum and substantive_work[kind]
            historical_route |= material
            measured_games = max(measured_games, int(sample))
            cautions.append('Historical scoring-area work is measured, but its presence in both latest team games and the recent team share are not verified.')
            if material:
                break
            cautions.append('Historical scoring-area work is present but below the declared main-card volume requirements; a few old opportunities are not a primary selection case.')
    # The same-cutoff league comparison is already saved by capture_matchup.
    # Top quartile is a declared editorial description, never a TD-conversion
    # estimate or a multiplier on the model probability. Use its existing
    # minimum coverage (two opponent games and eight measured defenses).
    scouting = analysis.get('scouting_inputs') or {}
    benchmark_cutoff, forecast_cutoff = _time(scouting.get('cutoff')), _time(snapshot)
    matchup_supported = False
    receiving_matchup = False
    if benchmark_cutoff and forecast_cutoff and benchmark_cutoff <= forecast_cutoff:
        for benchmark in scouting.get('benchmarks') or []:
            channel = benchmark.get('channel')
            kind = {'rush': 'rush', 'pass': 'target'}.get(channel)
            percentile = _nonnegative(benchmark.get('allowed_percentile'))
            count = _nonnegative(benchmark.get('games'))
            defenses = _nonnegative(benchmark.get('defenses'))
            epa = benchmark.get('epa_allowed')
            if (not kind or not work[kind] or percentile is None or percentile > 1
                    or count is None or count < 2 or defenses is None or defenses < 8 or not _number(epa)):
                continue
            favorable = percentile >= COVERAGE_RULES['favorable_epa_allowed_percentile']
            matchup_supported |= favorable
            receiving_matchup |= favorable and channel == 'pass' and substantive_work[kind]
            text = (f"The opponent's {channel} EPA allowed is higher than approximately {percentile:.0%} of the {int(defenses)} measured defenses in this league, using {int(count)} opponent games; higher means more allowed.")
            if favorable:
                text += ' This falls in the most permissive quarter of that sample.'
            text += ' This is an overall channel comparison, not a position-specific touchdown-conversion rate.'
            add('matchup' if favorable else 'matchup_context', text,
                'saved same-cutoff league play-by-play EPA comparison', 'up to six prior opponent games',
                channel+'_epa_allowed_percentile', percentile, 'percentile', epa_allowed=epa,
                measured_games=int(count), compared_defenses=int(defenses), benchmark_cutoff=scouting['cutoff'])
            if favorable:
                cautions.append('The EPA comparison is not adjusted here for opponent schedule strength and does not establish a touchdown-conversion edge.')
    if not (recent_route or historical_route or receiving_matchup):
        missing.append('No measured scoring-area role or benchmark-supported receiving matchup meets the main-card coverage rules: at least 0.5 inside-five carries or 1 inside-20 carry/scoring-area target per game with substantive current workload. Missing charting is not zero opportunity.')
    if receiving_matchup and not (recent_route or historical_route):
        cautions.append('The receiving case rests on current workload and overall passing matchup; specific recent scoring-area targets remain unverified.')

    # Raw positional totals are useful context, not evidence of an advantage.
    opponent_games = _nonnegative(f.get('opponent_games'))
    allowed = _nonnegative(f.get('opp_position_td'))
    if opponent_games is not None and opponent_games >= 2 and allowed is not None:
        add('matchup_context', f"The opponent allowed {allowed:.2f} touchdowns per game to this position across {int(opponent_games)} recent games; no comparable league benchmark is supplied.",
            'saved prior-game box-score features', 'up to six prior opponent games',
            'opp_position_td', allowed, 'weighted per game', measured_games=int(opponent_games))
    availability = (analysis.get('current_context') or {}).get('availability') or {}
    if availability.get('status') not in ('available', 'active', 'healthy', 'probable'):
        cautions.append('Current availability is not confirmed; historical workload does not establish active status for this game.')
    if not games and detail.get('games'):
        cautions.append('The per-game evidence does not establish two source-timestamped games available at the saved cutoff.')
    if any(fact.get('provenance') == 'aggregate_snapshot' for fact in facts):
        cautions.append('Legacy aggregate features preserve measured counts but not every original game identity or observation time.')
    tier = ('recent_verified' if substantive_role and recent_route else
            'historical_supported' if substantive_role and (historical_route or receiving_matchup) else
            'workload_only' if current_role else 'insufficient')
    return {'version': 'college_evidence_v1', 'supported': bool(substantive_role and (recent_route or historical_route or receiving_matchup) and not missing),
            'reasons': reasons, 'cautions': list(dict.fromkeys(cautions)), 'missing': missing,
            'current_role_supported': current_role, 'scoring_area_supported': recent_route or historical_route,
            'substantive_current_role_supported': substantive_role,
            'matchup_supported': matchup_supported, 'receiving_matchup_supported': receiving_matchup,
            'recent_scoring_role_verified': recent_route,
            'evidence_tier': tier, 'evidence_strength': tier, 'measured_games': measured_games,
            'facts': facts, 'coverage_rules': dict(COVERAGE_RULES),
            'note': 'Measured football evidence for editorial research; no probability adjustment, calibrated scenario, or validated betting edge is created.'}
