import { test, expect, type Page } from "@playwright/test";

const canonical = "111111111111111111111111";
const legacy = "54649f234e2a303b1a4eaf18"; // slipId("g|anytime_td|Player")
const date = "2099-01-02";
const kickoff = `${date}T18:00:00Z`;
const td = { game_id: "g", player_id: "p", player_name: "Player", selection_id: canonical,
  legacy_selection_ids: [legacy], league_id: "nfl", team: "KC", home_abbr: "KC", away_abbr: "BUF",
  kickoff_utc: kickoff, book_price: 160, bookmaker: "Original book", forecast: { p_estimate: .5 },
  result: "scored", retrospective: false, decision: { research_candidate: { player_id: "p" }, recommended_bet: null } };
const research = { id: canonical, legacy_selection_ids: [legacy], outcome_id: "o", game_id: "g", league: "nfl",
  player: "Player", team: "KC", opponent: "BUF", matchup: "BUF at KC", kickoff, market: "anytime_td", pick: "Anytime TD",
  book: "New observed book", price: 350, probability: .5, break_even: .22, conservative_ev: null,
  availability: "active", model: "test", prediction_at: "2026-12-05T12:00:00Z", data_cutoff: "2026-12-05T11:00:00Z",
  qualification: { eligible: false, reasons: [], verified_at: "2026-12-05T12:00:00Z", valid_until: "2099-01-02T17:00:00Z", minimum_american_odds: null },
  evidence: [], risks: [], offers: [], changes: [] };
const bookmark = { id: legacy, game_id: "g", player: "Player", pick: "Player anytime touchdown", kickoff,
  book: "Original book", price: 190, saved_at: "2026-12-05T12:00:00Z" };

async function fixture(page: Page, initial: any[] = []) {
  let saved = [...initial];
  const writes: any[] = [];
  const state = { watchlistFailed: false, tdFailed: false, betsFailed: false, tdEmpty: false, savedQuery: "" };
  const json = (route: any, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/backend/v1/watchlist", async route => {
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON(); writes.push(body);
      saved = body.action === "save" ? [...saved, body.selection] : saved.filter(item => item.id !== body.id);
    }
    return json(route, { saved }, state.watchlistFailed ? 503 : 200);
  });
  await page.route("**/api/backend/v1/best-bets?**", route => json(route, { spreads: [], prices: [] }, state.betsFailed ? 503 : 200));
  await page.route("**/api/backend/v1/ats?**", route => json(route, { rows: [] }));
  await page.route("**/api/backend/v1/anytime-td/replay?**", route => json(route, { rows: state.tdEmpty ? [] : [td] }, state.tdFailed ? 503 : 200));
  await page.route("**/api/backend/v1/desk?**", route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.has("saved")) state.savedQuery = params.get("saved") || "";
    const rows = !params.has("saved") || saved.some(item => [canonical, legacy].includes(item.id)) ? [research] : [];
    return json(route, { rows, total: rows.length, offset: 0, limit: 30, books: [research.book], qualified: 0,
      changed: 0, blockers: [], status: "ready", checked_at: "2026-12-05T12:00:00Z", updated_at: "2026-12-05T12:00:00Z",
      date, league: "nfl", games: [{ id: "g", league: "nfl", matchup: "BUF at KC", kickoff }], note: "" });
  });
  return { state, writes };
}

async function open(page: Page) {
  await page.goto(`/?league=nfl&date=${date}`);
  await page.getByRole("button", { name: "Touchdowns", exact: true }).click();
}

test("Home and Research share new saves and removals without replacing saved prices", async ({ page }) => {
  const { writes } = await fixture(page);
  await open(page);
  await page.getByRole("button", { name: /Explore more research/ }).click();
  const home = page.getByRole("region", { name: `Picks for ${date}` });
  const desk = page.locator(".desk-card");
  await expect(desk.getByRole("button", { name: "Save Player Anytime TD", exact: true })).toBeEnabled();
  await home.getByRole("button", { name: "Save selection", exact: true }).click();
  await expect(desk.getByRole("button", { name: "Unsave Player Anytime TD", exact: true })).toHaveAttribute("aria-pressed", "true");
  expect(writes).toHaveLength(1);
  expect(writes[0].id).toBe(canonical);
  expect(writes[0].selection.price).toBe(160);
  await page.getByRole("button", { name: /Saved selections/ }).click();
  await expect(page.locator("#saved-picks-panel")).toContainText("+160");
  await expect(page.locator("#saved-picks-panel")).not.toContainText("+350");
  await desk.getByRole("button", { name: "Unsave Player Anytime TD", exact: true }).click();
  await expect(home.getByRole("button", { name: "Save selection", exact: true })).toBeVisible();
  await expect(page.locator("#saved-picks-panel")).toContainText("Save a selection to follow its result here.");
});

test("legacy Home bookmarks remain saved in Research, survive failed sync, and remove by original ID", async ({ page }) => {
  const { state, writes } = await fixture(page, [bookmark]);
  await open(page);
  const home = page.getByRole("region", { name: `Picks for ${date}` });
  await expect(home.getByRole("button", { name: "Saved", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: /Explore more research/ }).click();
  await page.getByRole("button", { name: "Saved (1)", exact: true }).click();
  const desk = page.locator(".desk-card");
  await expect(desk.getByRole("button", { name: "Unsave Player Anytime TD", exact: true })).toBeVisible();
  await expect.poll(() => state.savedQuery).toBe(legacy);
  await page.getByRole("button", { name: /Saved selections/ }).click();
  state.watchlistFailed = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(home.getByRole("alert")).toContainText("Saved selections could not sync");
  await expect(page.locator("#saved-picks-panel")).toContainText("+190");
  expect(writes).toHaveLength(0);
  state.watchlistFailed = false;
  await home.getByRole("button", { name: "Retry saved selections", exact: true }).click();
  await expect(desk.getByRole("button", { name: "Unsave Player Anytime TD", exact: true })).toBeEnabled();
  await desk.getByRole("button", { name: "Unsave Player Anytime TD", exact: true }).click();
  expect(writes).toHaveLength(1);
  expect(writes[0].id).toBe(legacy);
  await expect(home.getByRole("button", { name: "Save selection", exact: true })).toBeVisible();
});

test("TD failure is retryable and independent from best-bets failure or a successful empty response", async ({ page }) => {
  const { state } = await fixture(page);
  state.tdFailed = true; state.betsFailed = true;
  await open(page);
  const home = page.getByRole("region", { name: `Picks for ${date}` });
  await expect(home.getByRole("alert")).toContainText("Touchdown picks could not load");
  await expect(home).not.toContainText("No anytime touchdown");
  state.tdFailed = false;
  await home.getByRole("button", { name: "Retry picks", exact: true }).click();
  await expect(home.getByRole("heading", { name: "Player", exact: true })).toBeVisible();
  await expect(home.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Props", exact: true }).click();
  await expect(home.getByRole("alert")).toContainText("Selected picks could not load");
  state.betsFailed = false;
  await home.getByRole("button", { name: "Retry picks", exact: true }).click();
  await expect(home).toContainText("No prop is on the card for this day.");
  state.tdEmpty = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await page.getByRole("button", { name: "Touchdowns", exact: true }).click();
  await expect(home).toContainText("No anytime touchdown is on the card for this day.");
});
