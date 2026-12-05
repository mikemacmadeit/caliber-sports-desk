"use client";

import { useState } from "react";
import { club, type Club } from "@/lib/teams";

const SIZE = {
  xs: "h-6 w-6 text-[9px]",
  sm: "h-8 w-8 text-[11px]",
  md: "h-14 w-14 text-lg",
  lg: "h-20 w-20 text-2xl",
  fluid: "h-12 w-12 text-base sm:h-14 sm:w-14 sm:text-lg",
} as const;

export function TeamMark({
  abbr,
  team: given,
  size = "md",
  tone = "tile",
}: {
  abbr?: string;
  team?: Club;
  size?: keyof typeof SIZE;
  tone?: "tile" | "plain";
}) {
  const team = given ?? club(abbr);
  const [failed, setFailed] = useState(!team.logo);
  const plain = tone === "plain";

  return (
    <span
      className={`relative grid shrink-0 place-items-center overflow-hidden ${SIZE[size]}`}
      style={plain
        ? { boxShadow: `inset 0 0 0 1px ${team.primary}` }
        : { background: "#F4F1EA", boxShadow: `inset 0 0 0 1.5px ${team.primary}` }}
      title={`${team.city} ${team.nick}`}
    >
      {failed ? (
        <span className="font-display uppercase leading-none tracking-tight" style={{ color: plain ? "#F4F6FB" : team.primary }}>
          {team.abbr.slice(0, 3)}
        </span>
      ) : (
        // Club marks are served by the league art host. The monogram stands in if that request fails.
        <img
          src={team.logo}
          alt=""
          referrerPolicy="no-referrer"
          loading="lazy"
          decoding="async"
          className={plain ? "h-[92%] w-[92%] object-contain" : "h-[78%] w-[78%] object-contain"}
          onError={() => setFailed(true)}
        />
      )}
      <span className="absolute inset-x-0 bottom-0 h-[3px]" style={{ background: team.secondary }} />
    </span>
  );
}
