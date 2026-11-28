"""Free ESPN-derived SportsDataverse opportunities, separate from source box scores.

No season aggregates enter a prediction. Exact game/team/player IDs only; final
games only; nullified plays, kneels, spikes and conversions are excluded. Downloads
are cached with observation timestamps and hashes. Missing identities stay missing.
"""
import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pandas as pd

from spe.config import settings
from spe.db.base import as_utc
from spe.db.models import Game, Player, PlayerGameStat, ProviderIdMap, Team
from spe.integrity.assignments import canonical_team_map
from spe.models.player_td.desk_opportunity import canonical_team

BASE = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
TEAM_MEASUREMENT_VERSION = 'sportsdataverse_drive_clock_v1'
PBP_COLUMNS = ["game_id", "id", "pos_team_id", "homeTeamId", "awayTeamId", "rush", "target",
    "penalty_no_play", "penalty_negated_play", "kneel_down", "sack", "type.text", "rusher_player_id",
    "receiver_player_id", "start.yardsToEndzone", "status_type_completed", "period"]
TEAM_COLUMNS = ['pass', 'drive.id', 'clock.minutes', 'clock.seconds', 'touchdown', 'is_turnover']


def _read_asset(path):
    # Optional source fields may disappear without erasing the existing player
    # opportunity feed. Missing timing/drive measurements stay unknown.
    import pyarrow.parquet as pq
    available = pq.ParquetFile(path).schema.names
    return pd.read_parquet(path, columns=PBP_COLUMNS+[key for key in TEAM_COLUMNS if key in available],
                           use_threads=False)


def has_current_team_measurements(path):
    try:
        with path.open(encoding='utf-8') as source:
            payload = json.load(source)
        return isinstance(payload, dict) and payload.get('team_measurement_version') == TEAM_MEASUREMENT_VERSION
    except (OSError, ValueError):
        return False


def source_team_measurements(frame, games, aliases, observed_at):
    """Recover measurements from actual ESPN drive IDs and quarter clocks.

    Match the historical rich-feature definition: regulation scrimmage plays,
    excluding nullified plays, kneels/spikes/conversions, and 1–60 second clock
    differences within the same drive and period. Never infer a drive boundary.
    """
    if 'pass' not in frame:
        return []
    observed = as_utc(observed_at)
    if observed is None:
        return []
    f = frame.drop_duplicates(['game_id', 'id'], keep='last')
    valid = f['status_type_completed'].fillna(False).astype(bool)
    valid &= f['rush'].fillna(False).astype(bool) | f['pass'].fillna(False).astype(bool)
    valid &= pd.to_numeric(f['period'], errors='coerce').isin([1, 2, 3, 4])
    for key in ('penalty_no_play', 'penalty_negated_play', 'kneel_down'):
        valid &= ~f[key].fillna(False).astype(bool)
    valid &= ~f['type.text'].fillna('').str.contains('kneel|spike|penalty|two.point|extra.point|conversion', case=False, regex=True)
    f = f.loc[valid].copy()
    result = []
    for (external_game, external_team), plays in f.groupby(['game_id', 'pos_team_id'], sort=False):
        game = games.get(external_id(external_game))
        if not game or observed < as_utc(game['kickoff_utc']):
            continue
        team = canonical_team('fbs:'+str(external_id(external_team)), aliases)
        if team not in (game['home'], game['away']):
            continue
        # Every source play must identify the actual game sides.
        sides = {(canonical_team('fbs:'+str(external_id(home)), aliases),
                  canonical_team('fbs:'+str(external_id(away)), aliases))
                 for home, away in plays[['homeTeamId', 'awayTeamId']].itertuples(index=False, name=None)}
        if sides != {(game['home'], game['away'])}:
            continue
        opponent = game['away'] if team == game['home'] else game['home']
        drives = plays.get('drive.id', pd.Series(index=plays.index, dtype='string')).astype('string').str.strip()
        drive_known = drives.notna() & ~drives.str.lower().isin(['', 'nan', 'none', 'null'])
        minute = pd.to_numeric(plays.get('clock.minutes', pd.Series(index=plays.index, dtype=float)), errors='coerce')
        second = pd.to_numeric(plays.get('clock.seconds', pd.Series(index=plays.index, dtype=float)), errors='coerce')
        seconds = 60*minute+second
        clock_known = minute.between(0,15) & second.between(0,59) & seconds.between(0,900) & minute.mod(1).eq(0) & second.mod(1).eq(0)
        yard = pd.to_numeric(plays['start.yardsToEndzone'], errors='coerce')
        field_known = yard.between(0,100)
        field_coverage, drive_coverage, clock_coverage = (float(part.mean()) for part in (field_known, drive_known, clock_known))
        trips = int(drives[field_known & drive_known & yard.le(20)].nunique()) if min(field_coverage, drive_coverage) >= .98 else None
        pace, interval_count = None, 0
        # Partial clocks could bridge an unobserved snap. Leave that team's pace
        # unknown instead of treating a multi-play interval as one play.
        if drive_coverage == 1 and clock_coverage == 1:
            ordered = pd.DataFrame({'period':plays['period'], 'drive':drives, 'seconds':seconds}).sort_values('seconds', ascending=False)
            intervals = -ordered.groupby(['period', 'drive'])['seconds'].diff()
            intervals = intervals[intervals.between(1,60)]
            interval_count = len(intervals)
            pace = float(intervals.mean()) if interval_count else None
        td_rate = None
        if trips and all(key in plays and plays[key].notna().all() for key in ('touchdown', 'is_turnover')):
            scores = field_known & drive_known & yard.le(20) & plays['touchdown'].astype(bool) & ~plays['is_turnover'].astype(bool)
            td_rate = float(scores.sum()/trips)
        result.append({'version':TEAM_MEASUREMENT_VERSION, 'source':'sportsdataverse_espn',
            'source_fields':{'drive':'drive.id', 'period':'period', 'clock':['clock.minutes','clock.seconds'],
                             'field_position':'start.yardsToEndzone', 'touchdown':'touchdown', 'turnover':'is_turnover'},
            'game_id':game['game_id'], 'team_id':team, 'opponent_id':opponent,
            'kickoff_utc':game['kickoff_utc'], 'observed_at':observed.isoformat(),
            'plays':len(plays), 'field_coverage':field_coverage, 'drive_coverage':drive_coverage,
            'clock_coverage':clock_coverage, 'pace_intervals':interval_count,
            'pace':pace, 'red_zone_drives':trips, 'red_zone_td_rate':td_rate})
    return result


def supplement_team_measurements(teams, measurements):
    """Fill missing rich metrics only for matching canonical game/team/opponent."""
    measured = {(row['game_id'].split(':')[-1], row['team_id']):row for row in measurements}
    result = []
    for original in teams:
        row = dict(original)
        source = measured.get((row['game_id'].split(':')[-1], row['team_id']))
        filled = []
        if (source and source.get('version') == TEAM_MEASUREMENT_VERSION
                and source['opponent_id'] == row['opponent_id']
                and as_utc(source['kickoff_utc']) == as_utc(row['kickoff_utc'])):
            if row.get('pace') is None and source.get('pace') is not None:
                row['pace'] = source['pace']
                filled.append('pace')
            missing_trips = row.get('red_zone_drives') is None or min(
                row.get('drive_coverage') or 0, row.get('field_coverage') or 0) < .98
            missing_rate = row.get('red_zone_td_rate') is None and source.get('red_zone_td_rate') is not None
            if source.get('red_zone_drives') is not None and (missing_trips or missing_rate):
                # The numerator and denominator must come from the same feed.
                for metric in ('red_zone_drives', 'red_zone_td_rate'):
                    row[metric] = source[metric]
                    filled.append(metric)
            if filled:
                row['sportsdataverse_team_measurements'] = {**source, 'applied_metrics':filled}
                # Later observations cannot silently backfill an earlier live
                # prediction. Original pregame receipts are never touched.
                row['observed_at'] = max(as_utc(row['observed_at']), as_utc(source['observed_at'])).isoformat()
                # Keep original play-feed coverage intact. The nested component
                # declares the drive/clock/field coverage of the applied metrics.
        result.append(row)
    return result


def external_id(value):
    if value is None or pd.isna(value):
        return None
    try:
        number = float(value)
        return str(int(number)) if number.is_integer() else None
    except (ValueError, TypeError):
        return None


def load_asset(year, *, refresh=False, client=None):
    root = settings.parquet_dir.parent / "cache" / "sportsdataverse"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"play_by_play_{year}.parquet"
    meta = path.with_suffix(".source.json")
    now = datetime.now(UTC)
    frame = None
    if path.exists() and refresh and now.timestamp()-path.stat().st_mtime < 21600:
        refresh = False
    if refresh or not path.exists():
        url = f"{BASE}/espn_cfb_pbp/{path.name}"
        response = (client or httpx).get(url, follow_redirects=True, timeout=90)
        response.raise_for_status()  # No automatic retry or paid fallback.
        tmp = path.with_suffix(".download")
        tmp.write_bytes(response.content)
        checksum = hashlib.sha256(response.content).hexdigest()
        del response
        from spe.ops.memory import release_processing_memory
        release_processing_memory()
        # Decode once, without parallel Arrow buffers, before replacing good data.
        frame = _read_asset(tmp)
        tmp.replace(path)
        meta.write_text(json.dumps({"source":url,"observed_at":now.isoformat(),
            "sha256":checksum}))
    if not meta.exists():
        with path.open('rb') as source_file:
            checksum = hashlib.file_digest(source_file, 'sha256').hexdigest()
        meta.write_text(json.dumps({"source":f"{BASE}/espn_cfb_pbp/{path.name}",
            "observed_at":datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
            "sha256":checksum}))
    return (frame if frame is not None else _read_asset(path)), json.loads(meta.read_text())


def summarize(frame, games, members, player_ids, aliases, observed_at):
    """Pure normalization boundary, shared by tests and the actual importer."""
    df = frame.drop_duplicates(["game_id", "id"], keep="last")
    valid = df["status_type_completed"].fillna(False).astype(bool)
    for field in ("penalty_no_play", "penalty_negated_play", "kneel_down"):
        valid &= ~df[field].fillna(False).astype(bool)
    if 'sack' in df:
        valid &= ~df['sack'].fillna(False).astype(bool)
    valid &= ~df["type.text"].fillna("").str.contains("sack|kneel|spike|two.point|extra.point|conversion",case=False,regex=True)
    valid &= df["rush"].fillna(False).astype(bool) | df["target"].fillna(False).astype(bool)
    df = df.loc[valid]
    team_stats, player_stats = {}, {}
    unmatched_games = set()
    conflicts = 0
    # Do not materialize a second season-sized list of Python dictionaries.
    for values in df.itertuples(index=False, name=None):
        row = dict(zip(df.columns, values))
        gid = external_id(row["game_id"])
        game = games.get(gid)
        if game is None:
            unmatched_games.add(gid)
            continue
        team = canonical_team("fbs:"+str(external_id(row["pos_team_id"])),aliases)
        home = canonical_team("fbs:"+str(external_id(row["homeTeamId"])),aliases)
        away = canonical_team("fbs:"+str(external_id(row["awayTeamId"])),aliases)
        if {home,away}!={game["home"],game["away"]} or team not in {home,away}:
            conflicts += 1
            continue
        key = (gid,team)
        t = team_stats.setdefault(key,{"game_id":game["game_id"],"team_id":team,
            "opponent_id":away if team==home else home,"kickoff_utc":game["kickoff_utc"],
            "observed_at":observed_at,"source":"sportsdataverse_espn", "touches":0,"identified":0,
            "field_known":0, "rushes":0,"targets":0,"identified_rushes":0,"identified_targets":0,
            "rush_field_known":0, "target_field_known":0,
            "inside5_carries":0, "inside20_carries":0,
            "inside5_targets":0, "inside20_targets":0})
        kind = "rush" if pd.notna(row.get("rush")) and row["rush"] == True else "target"
        t["touches"] += 1
        t["rushes" if kind=="rush" else "targets"] += 1
        yard = row.get("start.yardsToEndzone")
        field_known = pd.notna(yard) and 0 <= float(yard) <= 100
        t["field_known"] += int(field_known)
        t[kind+"_field_known"] += int(field_known)
        # Team denominators include unidentified players. Summing identified
        # player rows would exaggerate a known player's scoring-area share.
        if field_known:
            for distance in (5, 20):
                if float(yard) <= distance:
                    t[f"inside{distance}_"+("carries" if kind=="rush" else "targets")] += 1
        external = external_id(row["rusher_player_id" if kind=="rush" else "receiver_player_id"])
        player = player_ids.get(external)
        if not player or (gid,player,team) not in members:
            continue
        t["identified"] += 1
        t["identified_rushes" if kind=="rush" else "identified_targets"] += 1
        pk = (gid,team,player)
        p = player_stats.setdefault(pk,{k:v for k,v in t.items() if k in (
            "game_id","team_id","kickoff_utc","observed_at","source")})
        p["player_id"] = player
        for metric in ("targets","carries","inside20_carries","inside5_carries","inside20_targets","inside5_targets"):
            p.setdefault(metric,0)
        p["carries" if kind=="rush" else "targets"] += 1
        if field_known:
            for distance in (5,20):
                if float(yard)<=distance:
                    p[f"inside{distance}_"+("carries" if kind=="rush" else "targets")] += 1
    for key,t in team_stats.items():
        t["identity_coverage"] = t["identified"]/t["touches"]
        t["field_coverage"] = t["field_known"]/t["touches"]
        t["rush_coverage"] = t["identified_rushes"]/t["rushes"] if t["rushes"] else 1.
        t["target_coverage"] = t["identified_targets"]/t["targets"] if t["targets"] else 1.
        t["rush_field_coverage"] = t["rush_field_known"]/t["rushes"] if t["rushes"] else 1.
        t["target_field_coverage"] = t["target_field_known"]/t["targets"] if t["targets"] else 1.
    for (gid,team,_),p in player_stats.items():
        t=team_stats[(gid,team)]
        p["identity_coverage"]=min(t["identity_coverage"],t["field_coverage"])
        p["rush_coverage"]=min(t["rush_coverage"],t["field_coverage"])
        p["target_coverage"]=min(t["target_coverage"],t["field_coverage"])
        # Keep the fitted legacy coverage inputs unchanged. These additional
        # facts allow editorial evidence to evaluate each channel separately.
        for kind in ("rush", "target"):
            p[kind+"_identity_coverage"] = t[kind+"_coverage"]
            p[kind+"_field_coverage"] = t[kind+"_field_coverage"]
    measurements = source_team_measurements(frame, games, aliases, observed_at)
    return {"opportunity_games":list(team_stats.values()),"players":list(player_stats.values()),
            "team_measurements":measurements}, {
        "matched_team_games":len(team_stats),"player_games":len(player_stats),
        "unmatched_games":len(unmatched_games),"team_conflict_plays":conflicts,
        "identified_opportunities":sum(t["identified"] for t in team_stats.values()),
        "total_opportunities":sum(t["touches"] for t in team_stats.values()),
        "complete_team_games":sum(min(t['identity_coverage'],t['field_coverage'])>=.95 for t in team_stats.values()),
        "measured_pace_team_games":sum(r['pace'] is not None for r in measurements),
        "measured_red_zone_team_games":sum(r['red_zone_drives'] is not None for r in measurements)}


def refresh_free_college(db, *, years=(2023,2024,2025,2026), refresh=False):
    aliases=canonical_team_map(db.query(Team).all())
    candidates=defaultdict(list)
    start = datetime(min(years), 7, 1, tzinfo=UTC)
    end = datetime(max(years)+1, 7, 1, tzinfo=UTC)
    for g in db.query(Game).filter(Game.league_id=="fbs",Game.status=="final",Game.data_tier.notin_(("demo","alias")),
            Game.kickoff_utc >= start, Game.kickoff_utc < end):
        candidates[g.game_id.split(":")[-1]].append(g)
    games={gid:{"game_id":sorted(gs,key=lambda g:g.game_id.startswith('espn:'),reverse=True)[0].game_id,
        "home":canonical_team(gs[0].home_team_id,aliases),"away":canonical_team(gs[0].away_team_id,aliases),
        "kickoff_utc":as_utc(gs[0].kickoff_utc).isoformat()} for gid,gs in candidates.items()}
    members={(r.game_id.split(":")[-1],r.player_id,canonical_team(r.team_id,aliases))
        for r in db.query(PlayerGameStat.game_id, PlayerGameStat.player_id, PlayerGameStat.team_id).join(Game).filter(
            Game.league_id=="fbs",Game.status=="final",Game.kickoff_utc >= start, Game.kickoff_utc < end,
            PlayerGameStat.quality_status.notin_(("invalid","quarantined"))).yield_per(1000) if r.team_id}
    known={p.player_id for p in db.query(Player.player_id)}
    player_ids={p.removeprefix('fbs:'):p for p in known if p.startswith('fbs:')}
    for r in db.query(ProviderIdMap.external_id, ProviderIdMap.canonical_id, ProviderIdMap.confidence).filter(
            ProviderIdMap.provider=='espn',ProviderIdMap.entity_type=='player').yield_per(1000):
        if r.canonical_id in known and r.confidence>=.99:
            player_ids[r.external_id]=r.canonical_id
    path=settings.parquet_dir/'desk_evidence'/'fbs_free_opportunities.json'
    prior=json.loads(path.read_text()) if path.exists() else {}
    def previous_season(row):
        kick=as_utc(row['kickoff_utc'])
        return kick.year-int(kick.month<7) not in years
    result={"opportunity_games":[r for r in prior.get('opportunity_games',[]) if previous_season(r)],
            "players":[r for r in prior.get('players',[]) if previous_season(r)],
            "team_measurements":[r for r in prior.get('team_measurements',[]) if previous_season(r)],
            "team_measurement_version":TEAM_MEASUREMENT_VERSION,
            "sources":[r for r in prior.get('sources',[]) if not any(str(y) in str(r.get('source','')) for y in years)],
            "reports":{k:v for k,v in prior.get('reports',{}).items() if int(k) not in years}}
    del prior
    from spe.ops.memory import release_processing_memory
    release_processing_memory()
    for year in years:
        current=datetime.now(UTC)
        season=current.year-int(current.month<7)
        frame,source=load_asset(year,refresh=refresh and year>=season)
        payload,report=summarize(frame,games,members,player_ids,aliases,source['observed_at'])
        if not payload['opportunity_games'] or not payload['players']:
            raise ValueError("No matched college opportunities; retain previous evidence")
        for key in ('opportunity_games','players','team_measurements'):result[key].extend(payload[key])
        result['sources'].append(source);result['reports'][str(year)]=report
        del frame, payload
        release_processing_memory()
    path=settings.parquet_dir/'desk_evidence'/'fbs_free_opportunities.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as stream:
        json.dump(result, stream, allow_nan=False)
    tmp.replace(path)
    return result['reports']
