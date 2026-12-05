"use client";

import { useMemo, useState } from "react";
import { PropTable } from "@/components/PropTable";
import { TeamMark } from "@/components/TeamMark";
import type { PropRow } from "@/lib/api";
import { kickoffMs } from "@/lib/format";
import { presentTeam, type TeamMarkInfo } from "@/lib/teams";

// Browsing and sorting never create selections. Pick identities come from the saved server board.
export function PropExplorer({ rows }: { rows: PropRow[]; mode: "flat" }) {
  const [query, setQuery] = useState("");
  const [gameId, setGameId] = useState("all");
  const [team, setTeam] = useState("all");
  const [position, setPosition] = useState("all");
  const [sort, setSort] = useState<SortId>("prob");
  const [dir, setDir] = useState<Dir>("desc");

  const games = useMemo(() => gameChips(rows), [rows]);
  const teams = useMemo(() => teamChips(rows, gameId), [rows, gameId]);
  const positions = useMemo(() => {
    const names = new Set(rows.map((row) => row.position).filter((name): name is string => Boolean(name)));
    return [...names].sort();
  }, [rows]);

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return rows.filter((row) => {
      if (gameId !== "all" && row.game_id !== gameId) return false;
      if (team !== "all" && row.team !== team) return false;
      if (position !== "all" && row.position !== position) return false;
      if (!needle) return true;
      return `${row.player_name} ${row.team} ${row.opponent} ${row.position || ""}`.toLowerCase().includes(needle);
    }).sort((a, b) => compareRows(a, b, sort, dir));
  }, [rows, query, gameId, team, position, sort, dir]);


  const toolbar = (
    <div className="space-y-3">
      <div className="space-y-3">
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Find a player"
          className="field-input"
          aria-label="Find a player"
        />
        <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs uppercase tracking-wide text-mute">
          {visible.length} of {rows.length}
        </span>
        {SORTS.map((item) => (
          <TextChip
            key={item.id}
            active={sort === item.id}
            onClick={() => {
              if (sort === item.id) {
                setDir((current) => (current === "asc" ? "desc" : "asc"));
                return;
              }
              setSort(item.id);
              setDir(item.id === "name" || item.id === "team" ? "asc" : "desc");
            }}
          >
            {item.label}
            {sort === item.id ? (dir === "asc" ? " ↑" : " ↓") : ""}
          </TextChip>
        ))}
        </div>
      </div>
      {visible.length > 0 && visible.every((row) => row.book_price == null) ? (
        <p className="max-w-xl text-sm text-mute">Odds are not posted yet, so these cards show the chance only.</p>
      ) : null}
    </div>
  );

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        {games.length > 1 ? (
          <ChipRow>
            <TextChip active={gameId === "all"} onClick={() => { setGameId("all"); setTeam("all"); }}>
              All games
            </TextChip>
            {games.map((game) => (
              <button
                key={game.id}
                type="button"
                aria-pressed={gameId === game.id}
                onClick={() => {
                  setGameId(game.id === gameId ? "all" : game.id);
                  setTeam("all");
                }}
                className={`flex shrink-0 items-center gap-2 border px-2 py-1.5 ${
                  gameId === game.id ? "border-gold bg-gold text-ink-950" : "border-white/10 bg-ink-950 text-paper"
                }`}
              >
                <TeamMark team={markClub(game.away, game.awayMark, game.league)} size="sm" />
                <span className="font-display text-lg uppercase leading-none">
                  {game.away}
                  <span className={`mx-1 font-mono text-xs ${gameId === game.id ? "text-ink-950" : "text-gold"}`}>at</span>
                  {game.home}
                </span>
                <TeamMark team={markClub(game.home, game.homeMark, game.league)} size="sm" />
              </button>
            ))}
          </ChipRow>
        ) : null}
        {teams.length > 1 ? (
          <ChipRow>
            <TextChip active={team === "all"} onClick={() => setTeam("all")}>
              All teams
            </TextChip>
            {teams.map((club) => (
              <button
                key={club.abbr}
                type="button"
                aria-pressed={team === club.abbr}
                onClick={() => setTeam(club.abbr === team ? "all" : club.abbr)}
                className={`flex shrink-0 items-center gap-2 border px-2 py-1 ${
                  team === club.abbr ? "border-gold bg-gold text-ink-950" : "border-white/10 text-paper"
                }`}
              >
                <TeamMark team={club} size="sm" />
                <span className="font-display text-lg uppercase leading-none">{club.abbr}</span>
              </button>
            ))}
          </ChipRow>
        ) : null}
        {positions.length > 1 ? (
          <ChipRow>
            <TextChip active={position === "all"} onClick={() => setPosition("all")}>
              All spots
            </TextChip>
            {positions.map((name) => (
              <TextChip key={name} active={position === name} onClick={() => setPosition(name === position ? "all" : name)}>
                {name}
              </TextChip>
            ))}
          </ChipRow>
        ) : null}
      </div>

      {visible.length === 0 ? (
        <div className="space-y-3">
          {toolbar}
          <p className="text-sm text-mute">Nothing matches that filter.</p>
        </div>
      ) : null}

      {visible.length > 0 ? (
        <div className="space-y-3">
          {toolbar}
          <PropTable rows={visible} />
        </div>
      ) : null}


    </div>
  );
}

type SortId = "prob" | "name" | "ev" | "price" | "team" | "kick";
type Dir = "asc" | "desc";

const SORTS: { id: SortId; label: string }[] = [
  { id: "prob", label: "Chance" },
  { id: "name", label: "Name" },
  { id: "ev", label: "Value" },
  { id: "price", label: "Odds" },
  { id: "team", label: "Team" },
  { id: "kick", label: "Kickoff" },
];

function compareRows(a: PropRow, b: PropRow, sort: SortId, dir: Dir) {
  const sign = dir === "asc" ? 1 : -1;
  const byName = a.player_name.localeCompare(b.player_name);
  if (sort === "name") return byName * sign;
  if (sort === "team") return a.team.localeCompare(b.team) * sign || byName;
  if (sort === "kick") return a.kickoff_utc.localeCompare(b.kickoff_utc) * sign || byName;
  if (sort === "prob") return ((a.forecast.p_estimate ?? 0) - (b.forecast.p_estimate ?? 0)) * sign || byName;
  if (sort === "price") return missingLast(a.book_price, b.book_price, sign) || byName;
  const aEv = a.forecast.ev_after_haircut ?? a.forecast.ev;
  const bEv = b.forecast.ev_after_haircut ?? b.forecast.ev;
  return missingLast(aEv, bEv, sign) || byName;
}

function missingLast(a: number | null | undefined, b: number | null | undefined, sign: number) {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  return (a - b) * sign;
}

function gameChips(rows: PropRow[]) {
  const map = new Map<
    string,
    { id: string; away: string; home: string; kickoff: string; league: string; awayMark: TeamMarkInfo | null; homeMark: TeamMarkInfo | null }
  >();
  for (const row of rows) {
    if (map.has(row.game_id) || !row.away_abbr || !row.home_abbr) continue;
    map.set(row.game_id, {
      id: row.game_id,
      away: row.away_abbr,
      home: row.home_abbr,
      kickoff: row.kickoff_utc,
      league: row.league_id,
      awayMark: row.away_mark ?? null,
      homeMark: row.home_mark ?? null,
    });
  }
  return [...map.values()].sort(
    (a, b) => kickoffMs(a.kickoff) - kickoffMs(b.kickoff) || a.away.localeCompare(b.away),
  );
}

function teamChips(rows: PropRow[], gameId: string) {
  const map = new Map<string, ReturnType<typeof presentTeam>>();
  for (const row of rows) {
    if (gameId !== "all" && row.game_id !== gameId) continue;
    if (!row.team || map.has(row.team)) continue;
    map.set(row.team, presentTeam({ abbreviation: row.team, mark: row.team_mark, league: row.league_id }));
  }
  return [...map.values()].sort((a, b) => a.abbr.localeCompare(b.abbr));
}

function markClub(abbr: string, mark?: TeamMarkInfo | null, league?: string | null) {
  return presentTeam({ abbreviation: abbr, mark, league });
}

function ChipRow({ children }: { children: React.ReactNode }) {
  return <div className="flex gap-2 overflow-x-auto pb-1">{children}</div>;
}

function TextChip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`inline-flex min-h-11 shrink-0 items-center px-3 font-display text-base uppercase leading-none tracking-wide sm:text-lg ${
        active ? "bg-gold text-ink-950" : "border border-white/15 text-mute hover:text-paper"
      }`}
    >
      {children}
    </button>
  );
}
