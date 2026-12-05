"use client";

import { useState } from "react";
import { TodayDesk } from "@/components/TodayDesk";

/** Keep the optional research tools out of the daily picks flow. */
export function TodayResearch(props: { league: string; date: string }) {
  const [open, setOpen] = useState(false);
  const [visited, setVisited] = useState(false);
  return (
    <section className="border-t border-white/10 pt-3" aria-label="More research">
      <button type="button" aria-expanded={open} aria-controls="today-research" onClick={() => { setVisited(true); setOpen(!open); }} className="flex min-h-14 w-full items-center justify-between gap-4 rounded-md px-1 py-2 text-left">
        <span><span className="block text-sm font-medium text-paper">Explore more research</span><span className="mt-1 block text-xs text-mute">Experimental estimates, sportsbook comparisons and player filters.</span></span>
        <span aria-hidden="true" className="text-xl text-mute">{open ? "−" : "+"}</span>
      </button>
      <div id="today-research" hidden={!open} className="pt-5">
        {visited ? <TodayDesk {...props} initial={null} /> : null}
      </div>
    </section>
  );
}
