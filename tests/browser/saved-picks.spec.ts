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
  const state = { watchlistFailed: false, tdFailed: false, betsFailed: false, tdEmpty: false, tdLocked: false, tdStatus: "ready", missingTd: 0, savedQuery: "" };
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
  await page.route("**/api/backend/v1/anytime-td/replay?**", route => json(route, {
    rows: state.tdEmpty ? [] : state.tdLocked ? [{ game_id: "g", locked: true }] : [td], locked: state.tdLocked,
    refresh_status: state.tdStatus, unavailable_games: Array.from({ length: state.missingTd }, (_, i) => ({ game_id: `missing-${i}`, reason: "Awaiting availability" })),
  }, state.tdFailed ? 503 : 200));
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
  expect(writes[0].selection.player_id).toBe("p");
  expect(writes[0].selection.market_id).toBe("anytime_td");
  expect(writes[0].selection.side).toBe("yes");
  await page.getByRole("button", { name: /Saved selections/ }).click();
  await expect(page.locator("#saved-picks-panel")).toContainText("+160");
  await expect(page.locator("#saved-picks-panel")).not.toContainText("+350");
  await desk.getByRole("button", { name: "Unsave Player Anytime TD", exact: true }).click();
  await expect(home.getByRole("button", { name: "Save selection", exact: true })).toBeVisible();
  await expect(page.locator("#saved-picks-panel")).toContainText("Save a selection to follow its result here.");
});

test("Today preserves the selected spread probability and never explains another wager", async ({ page }) => {
  await fixture(page);
  const pick = { game_id: "g", kickoff_utc: kickoff, away_abbr: "BUF", home_abbr: "KC", ats_side: "away", ats_team: "BUF", ats_line: 7.5, ats_pick_label: "Bills +7.5", ats_probability: .55, book_price: -110 };
  await page.route("**/api/backend/v1/best-bets?**", route => route.fulfill({ json: { spreads: [pick], prices: [] } }));
  await page.route("**/api/backend/v1/ats?**", route => route.fulfill({ json: { rows: [{ ...pick, ats_side: "home", ats_team: "KC", ats_line: -7.5, ats_pick_label: "Chiefs -7.5", ats_probability: .8, predicted_margin: 12 }] } }));
  await open(page);
  await page.getByRole("button", { name: "Spreads", exact: true }).click();
  const home = page.getByRole("region", { name: `Picks for ${date}` });
  await expect(home).toContainText("55%");
  await expect(home).not.toContainText("80%");
  await expect(home).not.toContainText("losing by 12");
});

test("TD access and freshness survive an unrelated best-bets failure", async ({ page }) => {
  const { state } = await fixture(page);
  state.betsFailed = true; state.tdLocked = true; state.tdStatus = "stale"; state.missingTd = 2;
  await open(page);
  const home = page.getByRole("region", { name: `Picks for ${date}` });
  await expect(home).toContainText("open with a subscription");
  await expect(home).toContainText("touchdown update is overdue");
  await expect(home).toContainText("2 games have no current touchdown pick");
  await expect(home).not.toContainText("No anytime touchdown is on the card");
  state.tdLocked = false; state.tdStatus = "ready"; state.missingTd = 0;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(home.getByRole("heading", { name: "Player", exact: true })).toBeVisible();
  await expect(home).not.toContainText("open with a subscription");
  await expect(home).not.toContainText("overdue");
});

test("saved research and alternatives use account result coverage independently from current picks", async ({ page }) => {
  const alternate = { ...bookmark, id: "222222222222222222222222", player: "Alternative", pick: "Anytime TD", result: "win" };
  const research = { ...bookmark, id: "333333333333333333333333", player: "Research Receiver", pick: "Over 5.5 receptions", result: "loss" };
  const legacyUnknown = { ...bookmark, id: "444444444444444444444444", player: "Unidentified bookmark", result: "pending", result_reason: "identity_unconfirmed" };
  const { state } = await fixture(page, [alternate, research, legacyUnknown]);
  state.tdEmpty = true;
  await open(page);
  await page.getByRole("button", { name: /Saved selections/ }).click();
  const panel = page.locator("#saved-picks-panel");
  await expect(panel.getByRole("listitem").filter({ hasText: "Alternative" })).toContainText("Won");
  await expect(panel.getByRole("listitem").filter({ hasText: "Research Receiver" })).toContainText("Lost");
  await expect(panel.getByRole("listitem").filter({ hasText: "Unidentified bookmark" })).toContainText("Identity unconfirmed");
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
