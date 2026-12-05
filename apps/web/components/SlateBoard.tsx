"use client";

import { useMemo, useState } from "react";
import { GameCard } from "@/components/GameCard";
import type { SlateGame } from "@/lib/api";
import { presentTeam } from "@/lib/teams";
import { useBoardResource } from "@/lib/useBoardResource";
import { collapseSlateGames } from "@/lib/sameGame";
import type { SlateResponse } from "@/lib/api";

export function SlateBoard({
  games: initialGames,
  versions: initialVersions,
  path,
}: {
  games: SlateGame[];
  versions: Record<string, string>;
  path: string;
}) {
  const resource = useBoardResource<SlateResponse>(path);
  const games = useMemo(() => resource.data ? collapseSlateGames(resource.data.games) : initialGames, [resource.data, initialGames]);
  const versions = resource.data?.model_versions || initialVersions;
  const [query, setQuery] = useState("");
  const [conference, setConference] = useState("all");
  const conferences = useMemo(() => {
    const names = new Set(games.map((game) => game.conference).filter((name): name is string => Boolean(name)));
    return [...names].sort();
  }, [games]);
  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return [...games]
      .filter((game) => conference === "all" || game.conference === conference)
      .filter((game) => !needle || gameText(game).includes(needle))
      .sort((a, b) => +new Date(a.kickoff_utc) - +new Date(b.kickoff_utc));
  }, [games, query, conference]);
  const live = visible.filter((game) => ["in_progress", "halftime", "live"].includes(game.status));
  const finals = visible.filter((game) => ["final", "post"].includes(game.status));
  const upcoming = visible.filter((game) => !["in_progress", "halftime", "live", "final", "post"].includes(game.status));
  const featured = live[0] ?? upcoming[0] ?? finals[0];
  const restLive = live.filter((game) => game.game_id !== featured?.game_id);
  const rest = upcoming.filter((game) => game.game_id !== featured?.game_id);
  const restFinals = finals.filter((game) => game.game_id !== featured?.game_id);
  const college = rest.filter((game) => game.league_id === "fbs");
  const nfl = rest.filter((game) => game.league_id === "nfl");
  const finishedCollege = restFinals.filter((game) => game.league_id === "fbs");
  const finishedNfl = restFinals.filter((game) => game.league_id === "nfl");
  const finished =
    (featured?.league_id === "nfl"
      ? [
          { key: "nfl-final", title: "NFL", games: finishedNfl },
          { key: "fbs-final", title: "College", games: finishedCollege },
        ]
      : [
          { key: "fbs-final", title: "College", games: finishedCollege },
          { key: "nfl-final", title: "NFL", games: finishedNfl },
        ]
    ).filter((section) => section.games.length > 0);
  const sections =
    featured?.league_id === "nfl"
      ? [
          { key: "nfl", title: "NFL", games: nfl, note: weekMark(versions.nfl) },
          { key: "fbs", title: "College", games: college, note: weekMark(versions.fbs) },
        ]
      : [
          { key: "fbs", title: "College", games: college, note: weekMark(versions.fbs) },
          { key: "nfl", title: "NFL", games: nfl, note: weekMark(versions.nfl) },
        ];

  return (
    <div className="space-y-8">
      {resource.error ? <p role="alert" className="text-sm text-amber-200">The schedule could not refresh. Showing the last loaded status. <button className="min-h-11 text-gold" disabled={resource.loading} onClick={resource.retry}>Retry schedule</button></p> : null}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a team"
            className="field-input max-w-xs"
            aria-label="Find a team"
          />
          <span className="text-xs text-mute" role="status">
            {visible.length} of {games.length} games
          </span>
        </div>
        {conferences.length > 1 ? (
          <div className="flex gap-2 overflow-x-auto pb-1">
            <FilterChip active={conference === "all"} onClick={() => setConference("all")}>
              All
            </FilterChip>
            {conferences.map((name) => (
              <FilterChip key={name} active={conference === name} onClick={() => setConference(name)}>
                {name}
              </FilterChip>
            ))}
          </div>
        ) : null}
      </div>

      {featured ? <GameCard game={featured} featured /> : <p className="text-sm text-mute">No games match that filter.</p>}

      {restLive.length > 0 ? (
        <section className="space-y-4">
          <div className="flex items-end justify-between gap-4 border-b border-white/10 pb-3">
            <div>
              <p className="kicker kicker-signal">In progress</p>
              <h2 className="mt-2 font-display text-4xl uppercase leading-none tracking-wide">Live now</h2>
            </div>
            <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-signal">{restLive.length} on the field</p>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {restLive.map((game) => (
              <GameCard key={game.game_id} game={game} />
            ))}
          </div>
        </section>
      ) : null}

      {sections.map(
        (section) =>
          section.games.length > 0 && (
            <section key={section.key} className="space-y-4">
              <div className="flex items-end justify-between gap-4 border-b border-white/10 pb-3">
                <div>
                  <p className="kicker">Still to come</p>
                  <h2 className="mt-2 font-display text-4xl uppercase leading-none tracking-wide">{section.title}</h2>
                </div>
                <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-mute">
                  {section.games.length} games · {section.note}
                </p>
              </div>
              <div className="grid gap-4 xl:grid-cols-2">
                {section.games.map((game) => (
                  <GameCard key={game.game_id} game={game} />
                ))}
              </div>
            </section>
          ),
      )}

      {finished.map((section) => (
        <section key={section.key} className="space-y-4">
          <div className="flex items-end justify-between gap-4 border-b border-white/10 pb-3">
            <div>
              <p className="kicker">Final</p>
              <h2 className="mt-2 font-display text-4xl uppercase leading-none tracking-wide">{section.title}</h2>
            </div>
            <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-mute">{section.games.length} finished</p>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {section.games.map((game) => (
              <GameCard key={game.game_id} game={game} />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function gameText(game: SlateGame) {
  const away = presentTeam(game.away);
  const home = presentTeam(game.home);
  return [away.abbr, away.city, away.nick, home.abbr, home.city, home.nick, game.venue.name, game.conference]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function weekMark(value?: string) {
  const week = value?.match(/w(\d+)/i)?.[1];
  return week ? `W${week}` : value || "—";
}

function FilterChip({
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
      className={`min-h-11 shrink-0 rounded-md px-3 py-2 text-sm ${
        active ? "bg-gold text-ink-950" : "border border-white/15 text-mute hover:text-paper"
      }`}
    >
      {children}
    </button>
  );
}
