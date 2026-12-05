"use client";

import { useId, useMemo, useState } from "react";
import { PropTable } from "@/components/PropTable";
import type { PropRow } from "@/lib/api";
import { marketLabel } from "@/lib/format";

const ORDER = ["anytime_td", "rushing_yards", "receiving_yards", "receptions"];

export function GameMarkets({ rows }: { rows: PropRow[] }) {
  const groups = useMemo(() => {
    const map = new Map<string, PropRow[]>();
    for (const row of rows) {
      const list = map.get(row.market_id) || [];
      list.push(row);
      map.set(row.market_id, list);
    }
    return [...map.entries()].sort((a, b) => {
      const ai = ORDER.indexOf(a[0]);
      const bi = ORDER.indexOf(b[0]);
      return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
    });
  }, [rows]);

  const tabId = useId();
  const [active, setActive] = useState<string>(groups[0]?.[0] || "all");
  const visible = active === "all" ? rows : groups.find(([id]) => id === active)?.[1] || [];

  if (!rows.length) {
    return (
      <div className="plate px-5 py-8 text-sm text-mute">No priced player markets on this game yet.</div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Player markets">
        <Tab id={`${tabId}-all`} panelId={`${tabId}-panel`} active={active === "all"} onClick={() => setActive("all")} label={`All · ${rows.length}`} />
        {groups.map(([id, list]) => (
          <Tab
            key={id}
            id={`${tabId}-${id}`}
            panelId={`${tabId}-panel`}
            active={active === id}
            onClick={() => setActive(id)}
            label={`${marketLabel(id)} · ${list.length}`}
          />
        ))}
      </div>
      <div role="tabpanel" id={`${tabId}-panel`} aria-labelledby={`${tabId}-${active}`} tabIndex={0}><PropTable rows={visible} /></div>
    </div>
  );
}

function Tab({ id, panelId, active, onClick, label }: { id: string; panelId: string; active: boolean; onClick: () => void; label: string }) {
  return (
    <button
      type="button"
      role="tab"
      id={id}
      aria-selected={active}
      aria-controls={panelId}
      tabIndex={active ? 0 : -1}
      onKeyDown={event => {
        const tabs = Array.from(event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]') || []);
        const current = tabs.indexOf(event.currentTarget);
        const next = event.key === "ArrowRight" ? (current + 1) % tabs.length : event.key === "ArrowLeft" ? (current - 1 + tabs.length) % tabs.length : event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : null;
        if (next == null) return;
        event.preventDefault();
        tabs[next]?.focus();
        tabs[next]?.click();
      }}
      onClick={onClick}
      className={`min-h-11 rounded border px-3 py-2 font-mono text-xs uppercase tracking-wide transition ${
        active
          ? "border-gold bg-gold text-ink-950"
          : "border-white/15 text-mute hover:border-white/30 hover:text-paper"
      }`}
    >
      {label}
    </button>
  );
}
