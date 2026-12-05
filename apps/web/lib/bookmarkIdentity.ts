import type { SavedSelection } from "@/lib/desk";

export type BookmarkKey = { id: string; legacy_selection_ids?: string[] };

/** Match only canonical IDs or explicit server aliases; never guess by player name. */
export function findBookmark(saved: SavedSelection[], selection: BookmarkKey): SavedSelection | undefined {
  return saved.find(item => item.id === selection.id)
    || saved.find(item => selection.legacy_selection_ids?.includes(item.id));
}
