"""Serialize the saved selection facts without inventing observations."""


def build_evidence(row, football):
    analysis = row.get('desk_analysis') or {}
    projection = (analysis.get('combination') or {}).get('scoring_paths') or {}
    research = projection.get('research') or {}
    source = football.get('source') or research.get('source') or (
        'Saved pregame college box scores and play-by-play' if row.get('league_id') == 'fbs' else 'Saved pregame scoring-path inputs')
    cutoff = (row.get('forecast') or {}).get('data_cutoff')
    facts = [dict(reason) for reason in football['reasons'] if reason['kind'] in (
        'current_role', 'playing_time', 'scoring_area', 'historical_scoring_area', 'matchup', 'matchup_context')]
    paths = projection.get('paths') or []
    for path in sorted(paths, key=lambda p:p.get('unscaled_expected_tds', 0), reverse=True)[:3]:
        sample = path.get('player_sample', 0)
        estimated = path.get('path') == 'rec_endzone'
        label = 'estimated end-zone targets from field position and air yards' if estimated else path.get('label', path['path'])
        facts.append({'kind':'scoring_path', 'path':path['path'],
            'text':f"{sample:.0f} measured {label}; {path.get('recent_share',0):.0%} of the team's recent share and {path.get('projected_opportunities',0):.1f} projected opportunities.",
            'source':source, 'window':'Two-game share; up to six prior games for the measured count',
            'sample_size':sample, 'estimated':estimated})
        opponent_sample = path.get('opponent_position_sample', 0)
        if opponent_sample:
            facts.append({'kind':'opponent_path', 'path':path['path'],
                'text':f"On {opponent_sample:.0f} prior opportunities to this position, the opponent's adjusted touchdown conversion for {label} is {path.get('opponent_rate_ratio',1):.2f} times the league benchmark.",
                'source':source, 'window':'Available prior-game opponent scoring-path history',
                'sample_size':opponent_sample, 'estimated':estimated})
    return {'version':'td_evidence_v2', 'information_cutoff':cutoff, 'source':source,
        'measured_games':football.get('measured_games', min(projection.get('history_games',0), projection.get('opponent_games',0))),
        'evidence_tier':football.get('evidence_tier'), 'provenance':football.get('provenance'),
        'measurements':football.get('facts') or [],
        'facts':facts, 'note':'These facts support eligibility and explanation. Selection adds no probability or matchup bonus.'}
