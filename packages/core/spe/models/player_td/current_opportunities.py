"""Channel-specific opportunity inputs shared by training and serving.

Only completed prior games enter these features. Missing receiving identities do
not discard a well-covered rushing channel. No game outcome enters a feature.
"""
import math

from spe.db.base import as_utc


FEATURES = ['current_carries', 'current_targets', 'current_inside5_carries',
    'current_inside20_targets', 'current_rush_known', 'current_target_known',
    'current_carry_share', 'current_target_share', 'current_qb_carries',
    'current_qb_inside5_carries', 'role_carries', 'role_receptions',
    'role_recent_appearance_rate']


def _count(value):
    return (float(value) if isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0 else None)


def _iso(value):
    return value.isoformat() if hasattr(value, 'isoformat') else value


def _eligible(evidence, row, cutoff):
    try:
        return bool(row and evidence.recent([row], cutoff))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def opportunity_evidence(history, player, team, cutoff):
    """Save facts separately from fitted numerical inputs; no inferred activity.

    A complete feed can establish zero touches for an absent player. With any
    unidentified touches, an absent player row remains unknown instead.
    """
    evidence = getattr(history, 'evidence', None)
    result = {'version': 'current_opportunities_v1', 'window': 'latest two team games',
              'cutoff': _iso(cutoff), 'team_id': team, 'player_id': player,
              'reconstructed': bool(getattr(evidence, 'replay', False)), 'games': []}
    games = history.recent(history.teams.get(team, []), cutoff)[-2:]
    if evidence is None:
        return result
    observed = {r['game_id'].split(':')[-1]: r
                for r in evidence.players.get((player, team), [])
                if _eligible(evidence, r, cutoff)}
    recorded_games = {r['game_id'].split(':')[-1]
                      for r in evidence.players.get((player, team), [])}
    for game in games:
        gid = game['game_id'].split(':')[-1]
        team_box = evidence.game_teams.get((gid, team))
        player_box = observed.get(gid)
        valid = _eligible(evidence, team_box, cutoff)
        # Provenance is mandatory for the new facts, even when a legacy model
        # accepts an older aggregate. Missing source details are not invented.
        proven = bool(valid and team_box.get('source') and team_box.get('observed_at'))
        record = {'game_id': game['game_id'], 'kickoff_utc': _iso(game['kickoff_utc']),
                  'source_game_id': team_box.get('game_id') if team_box else None,
                  'source': team_box.get('source') if team_box else None,
                  'observed_at': _iso(team_box.get('observed_at')) if team_box else None,
                  'player_observed_at': _iso(player_box.get('observed_at')) if player_box else None,
                  'player_row_present': player_box is not None, 'channels': {}}
        record['recovered_after_cutoff'] = bool(valid and (
            as_utc(team_box['observed_at']) > cutoff
            or (player_box and as_utc(player_box['observed_at']) > cutoff))) if proven else False
        for kind, metric, total in (('rush', 'carries', 'rushes'), ('target', 'targets', 'targets')):
            identity = _count((team_box or {}).get(kind+'_coverage'))
            field = _count((team_box or {}).get(kind+'_field_coverage',
                                                (team_box or {}).get('field_coverage')))
            player_coverage = _count((player_box or {}).get(kind+'_identity_coverage',
                                                            (player_box or {}).get(kind+'_coverage')))
            coverage = min(identity or 0, field or 0,
                           player_coverage if player_box and player_coverage is not None else 1.)
            deferred_player = player_box is None and gid in recorded_games
            known = proven and .95 <= coverage <= 1 and not deferred_player and (player_box is not None or identity == 1.)
            counts = {key: (_count(player_box.get(key)) if player_box else 0.)
                      for key in (metric, 'inside5_'+metric, 'inside20_'+metric)}
            if any(value is None for value in counts.values()):
                known = False
            elif not 0 <= counts['inside5_'+metric] <= counts['inside20_'+metric] <= counts[metric]:
                known = False
            missing = []
            if not proven:
                missing.append('No source-timestamped team play-by-play available at cutoff.')
            elif coverage < .95:
                missing.append('Player identity or field-position coverage is incomplete for this channel.')
            elif deferred_player:
                missing.append('The player observation is unavailable at the saved cutoff; absence cannot establish zero.')
            elif player_box is None and identity != 1.:
                missing.append('An absent player row cannot be assigned zero while touches are unidentified.')
            elif not known:
                missing.append('Player opportunity counts are missing.')
            channel = {'known': bool(known), 'identity_coverage': identity,
                       'field_coverage': field, 'coverage': coverage, 'missing': missing,
                       'opportunities': counts[metric] if known else None,
                       'inside5': counts['inside5_'+metric] if known else None,
                       'inside20': counts['inside20_'+metric] if known else None,
                       'team_opportunities': _count((team_box or {}).get(total)) if proven else None}
            for distance in (5, 20):
                area = 'inside'+str(distance)
                denominator = _count((team_box or {}).get(area+'_'+metric)) if proven and (field or 0) >= .95 else None
                channel['team_'+area] = denominator
                numerator = channel[area]
                channel[area+'_share'] = (numerator/denominator if known and denominator
                                          and numerator <= denominator else None)
            record['channels'][kind] = channel
        result['games'].append(record)
    return result


def current_features(history, player, team, position, cutoff):
    result = {k: None for k in FEATURES[:4]}
    result.update(current_rush_known=0., current_target_known=0.,
                  current_carry_share=None, current_target_share=None,
                  current_qb_carries=None, current_qb_inside5_carries=None)
    result['current_opportunity_evidence'] = opportunity_evidence(history, player, team, cutoff)
    evidence = getattr(history, 'evidence', None)
    if evidence is None:
        return result
    # Use the latest two TEAM games. Never skip an absent player's recent game
    # to reach back to an old starter's appearances.
    games = history.recent(history.teams.get(team, []), cutoff)[-2:]
    if len(games) < 2:
        return result
    observed = {r['game_id'].split(':')[-1]: r
        for r in evidence.recent(evidence.players.get((player, team), []), cutoff)}
    for kind, count, area, share in (
        ('rush', 'carries', 'inside5_carries', 'current_carry_share'),
        ('target', 'targets', 'inside20_targets', 'current_target_share')):
        values, totals = [], []
        for game in games:
            gid = game['game_id'].split(':')[-1]
            team_box = evidence.game_teams.get((gid, team))
            if not team_box or not evidence.recent([team_box], cutoff):
                continue
            coverage = min(team_box.get(kind+'_coverage') or 0, team_box.get('field_coverage') or 0)
            if coverage < .95:
                continue
            player_box = observed.get(gid)
            if player_box and (player_box.get(kind+'_coverage') or 0) < .95:
                continue
            # Complete charting establishes zero touches, not active status.
            values.append((float((player_box or {}).get(count) or 0), float((player_box or {}).get(area) or 0)))
            totals.append(float(team_box.get('rushes' if kind=='rush' else 'targets') or 0))
        if len(values) == 2:
            n, area_count = (sum(v[i] for v in values)/2 for i in (0,1))
            result.update({f'current_{count}':n, f'current_{area}':area_count,
                           f'current_{kind}_known':1., share:min(1., n/max(sum(totals)/2, 1.))})
    if position == 'QB' and result['current_rush_known']:
        result['current_qb_carries'] = result['current_carries']
        result['current_qb_inside5_carries'] = result['current_inside5_carries']
    return result


def transform(features, profile):
    """Keep existing model inputs untouched; only new fitted profiles opt in."""
    if profile not in ('channels', 'current'):
        return features
    f = dict(features)
    if f.get('rush_pbp_known'):
        f.update(carries=f['free_carries'], gl_carries=f['free_inside5_carries'],
                 measured_inside5_carries=f['free_inside5_carries'],
                 measured_inside20_carries=f['free_inside20_carries'])
    if f.get('target_pbp_known'):
        f.update(targets=f['free_targets'], rz_targets=f['free_inside20_targets'],
                 measured_targets=f['free_targets'], measured_inside5_targets=f['free_inside5_targets'],
                 measured_inside20_targets=f['free_inside20_targets'])
    return f


def allocation_vector(features, kind, fallback, profile):
    if profile != 'current':
        return fallback
    if kind == 'rush' and features.get('current_rush_known'):
        n = max(0., features['current_carries']); area = min(n, max(0., features['current_inside5_carries']))
        return [n-area, area, 0.]
    if kind == 'rec' and features.get('current_target_known'):
        n = max(0., features['current_targets']); area = min(n, max(0., features['current_inside20_targets']))
        return [n-area, area, 0.]
    return fallback
