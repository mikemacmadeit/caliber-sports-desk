import { test, expect } from "@playwright/test";

test("schedule refreshes live scores, final and postponed status and recovers after failure", async ({ page }) => {
  const state = { status: "scheduled", home: 0, away: 0, failed: false };
  const game = () => ({ game_id: "browser-td-game", league_id: "fbs", conference: "Test", kickoff_utc: "2099-01-02T18:00:00Z",
    status: state.status, home_score: state.home, away_score: state.away, data_tier: "experimental", model_freshness_minutes: 1,
    away: { abbreviation: "BUF", name: "Buffalo", league_id: "nfl" }, home: { abbreviation: "KC", name: "Kansas City", league_id: "nfl" },
    venue: { name: "Test Stadium", surface: "turf", roof_type: "dome" }, weather: null });
  await page.route("**/api/backend/v1/slate?**", route => route.fulfill({ status: state.failed ? 503 : 200, json: { games: [game()], model_versions: {} } }));
  await page.goto("/schedule?league=fbs&date=2099-01-02");
  const card = page.locator('main a[href="/games/browser-td-game"]');
  await expect(card).toContainText("Next kickoff");
  for (const [status, home, away, label] of [["in_progress", 7, 3, "Live"], ["halftime", 14, 10, "Halftime"], ["final", 21, 17, "Final"]] as const) {
    Object.assign(state, { status, home, away });
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(card).toContainText(label);
    await expect(card).toContainText(`${away}–${home}`);
  }
  state.failed = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(page.locator('main [role="alert"]')).toContainText("schedule could not refresh");
  await expect(card).toContainText("17–21");
  state.failed = false; state.status = "postponed";
  await page.getByRole("button", { name: "Retry schedule" }).click();
  await expect(card).toContainText("Postponed");
  await expect(card).not.toContainText("17–21");
  await expect(page.locator('main [role="alert"]')).toHaveCount(0);
});
