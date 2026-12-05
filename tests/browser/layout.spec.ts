import { test, expect, type Locator, type Page } from "@playwright/test";

const date = "2099-01-01";

async function expectLocation(page: Page, path: string, query: Record<string, string>) {
  await expect(page).toHaveURL(url => url.pathname === path && Object.entries(query).every(([key, value]) => url.searchParams.get(key) === value));
}

async function expectControlsToFit(controls: Locator) {
  // Measure controls themselves: document overflow is clipped by the app's CSS.
  const clipped = await controls.evaluateAll(elements => elements.flatMap(element => {
    if (!element.getClientRects().length) return [];
    const box = element.getBoundingClientRect();
    return box.left < -1 || box.right > window.innerWidth + 1 || (element.clientWidth > 0 && element.scrollWidth > element.clientWidth + 1)
      ? [{ label: element.getAttribute("aria-label") || element.textContent?.trim() || element.tagName, left: box.left, right: box.right }]
      : [];
  }));
  expect(clipped).toEqual([]);
}

test("compact navigation preserves the slate and supports keyboard dismissal and text zoom", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await page.goto(`/ats?date=${date}&league=fbs`);
  const menu = page.getByRole("button", { name: "Menu", exact: true });
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expectControlsToFit(page.getByRole("navigation", { name: "Main navigation", exact: true }).locator("a, button"));
  const header = page.locator(".app-mobile-header");
  expect((await header.boundingBox())!.height).toBeLessThan(125);
  await expect(page.getByRole("link", { name: "Saved", exact: true })).toHaveAttribute("href", "/#saved-selections");

  await menu.click();
  const destinations = page.getByRole("navigation", { name: "All destinations" });
  await expect(destinations).toBeVisible();
  await expect(page.getByRole("button", { name: "Close", exact: true })).toHaveAttribute("aria-expanded", "true");
  await expect(destinations.getByRole("link", { name: "Spreads & Moneyline", exact: true })).toHaveAttribute("aria-current", "page");
  const propsLink = destinations.getByRole("link", { name: "Player Props", exact: true });
  const target = new URL((await propsLink.getAttribute("href"))!, "http://test.local");
  expect(target.searchParams.get("date")).toBe(date);
  expect(target.searchParams.get("league")).toBe("fbs");
  const heights = await destinations.locator("a").evaluateAll(links => links.map(link => link.getBoundingClientRect().height));
  expect(Math.min(...heights)).toBeGreaterThanOrEqual(44);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Escape");
  await expect(destinations).toBeHidden();
  await expect(menu).toBeFocused();

  await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
  await menu.click();
  await expect(destinations).toBeVisible();
  await expectControlsToFit(header.locator("a, button"));
  await expect.poll(async () => (await destinations.boundingBox())!.y + (await destinations.boundingBox())!.height).toBeLessThanOrEqual(901);
  await destinations.getByRole("link", { name: "Membership", exact: true }).focus();
  await expect(destinations.getByRole("link", { name: "Membership", exact: true })).toBeInViewport({ ratio: 1 });
  await page.keyboard.press("Escape");
  await expect(menu).toBeFocused();

  await page.evaluate(() => { document.documentElement.style.fontSize = ""; });
  await page.getByRole("link", { name: "Results", exact: true }).click();
  await expectLocation(page, "/track-record", { date, league: "fbs" });
  await expect(page.getByRole("heading", { name: "Caliber Results", exact: true })).toBeVisible();
});

test("player prop views keep date and league while old touchdown URLs redirect", async ({ page }) => {
  await page.goto(`/props?date=${date}&league=nfl`);
  const views = page.getByRole("navigation", { name: "Player props view" });
  await expect(views.getByRole("link", { name: "Our picks", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("navigation", { name: "Browse prop markets" })).toHaveCount(0);

  await views.getByRole("link", { name: "Browse all lines", exact: true }).click();
  await expectLocation(page, "/props", { date, league: "nfl", view: "browse", market: "receptions" });
  await expect(views.getByRole("link", { name: "Browse all lines", exact: true })).toHaveAttribute("aria-current", "page");
  await page.getByRole("navigation", { name: "Browse prop markets" }).getByRole("link", { name: "Rushing", exact: true }).click();
  await expectLocation(page, "/props", { date, league: "nfl", view: "browse", market: "rushing_yards" });
  await page.getByRole("navigation", { name: "League", exact: true }).getByRole("link", { name: "College football (FBS)", exact: true }).click();
  await expectLocation(page, "/props", { date, league: "fbs", view: "browse", market: "rushing_yards" });
  await views.getByRole("link", { name: "Our picks", exact: true }).click();
  await expectLocation(page, "/props", { date, league: "fbs", view: "picks" });
  expect(new URL(page.url()).searchParams.has("market")).toBe(false);
  await expect(page.getByRole("navigation", { name: "Browse prop markets" })).toHaveCount(0);

  await page.goto("/props?league=fbs&date=2099-01-02&market=anytime_td");
  await expectLocation(page, "/anytime-td", { date: "2099-01-02", league: "fbs" });
  expect(new URL(page.url()).searchParams.has("market")).toBe(false);
});

test("results date and calendar controls preserve the selected league", async ({ page }) => {
  await page.goto("/track-record?date=2099-01-02&month=2099-01&league=fbs");
  const dateInput = page.getByLabel("Results date", { exact: true });
  await expect(dateInput).toHaveValue("2099-01-02");
  const calendar = page.getByRole("region", { name: "Pick calendar" });
  await expect(calendar).toBeHidden();
  await dateInput.fill("2099-01-03");
  await page.getByRole("button", { name: "View results", exact: true }).click();
  await expectLocation(page, "/track-record", { date: "2099-01-03", league: "fbs" });
  await expect(dateInput).toHaveValue("2099-01-03");

  await page.getByText("Browse the monthly calendar", { exact: true }).click();
  const next = calendar.getByRole("link", { name: "Next month", exact: true });
  expect((await next.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await next.click();
  await expectLocation(page, "/track-record", { month: "2099-02", date: "2099-01-03", league: "fbs" });
  await expect(calendar.getByRole("heading", { name: "February 2099", exact: true })).toBeVisible();
  await calendar.getByRole("link", { name: /^February 2099 4,/ }).click();
  await expectLocation(page, "/track-record", { month: "2099-02", date: "2099-02-04", league: "fbs" });
  await expect(dateInput).toHaveValue("2099-02-04");
  await page.getByText("Browse the monthly calendar", { exact: true }).click();
  await expect(calendar.getByRole("link", { name: /^February 2099 4,/ })).toHaveAttribute("aria-current", "date");
});

test("account forms fit a small screen and missing reset links lead to recovery", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await page.goto("/login");
  await expect(page.getByRole("navigation", { name: "Main navigation", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Caliber home", exact: true })).toBeVisible();
  const password = page.getByLabel("Password", { exact: true });
  await expect(password).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Show password", exact: true }).click();
  await expect(password).toHaveAttribute("type", "text");
  await expect(page.getByRole("button", { name: "Hide password", exact: true })).toHaveAttribute("aria-pressed", "true");
  const controls = page.locator("main input, main button, main form a");
  await expectControlsToFit(controls);
  await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
  await expectControlsToFit(controls);

  await page.goto("/reset");
  await expect(page.getByRole("heading", { name: "A reset link is required", exact: true })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main navigation", exact: true })).toHaveCount(0);
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save password", exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "Request a new link", exact: true }).click();
  await expectLocation(page, "/forgot", {});
  await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
});
