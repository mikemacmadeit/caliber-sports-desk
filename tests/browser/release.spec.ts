import { test, expect } from "@playwright/test";

test("signup, verification, subscription, cancellation and logout", async ({ page, request }) => {
  const email = `browser-${Date.now()}@example.test`;
  await page.goto("/signup");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill("Test-passphrase-123!");
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page).toHaveURL(/\/account/);
  await expect(page.getByText(email, { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose membership", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Send verification email" }).click();
  await expect(page.getByRole("status")).toContainText("Verification email sent");
  const mail = await (await request.get(`http://127.0.0.1:8119/__test/mail?email=${encodeURIComponent(email)}`)).json();
  await page.goto(`/verify?token=${mail.token}`);
  await page.getByRole("button", { name: "Verify email", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Email verified", exact: true })).toBeVisible();
  await page.goto("/account");
  expect((await (await page.request.get("/api/auth/me")).json()).user.email_verified).toBe(true);
  await page.getByRole("button", { name: "Choose membership", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Test payment provider" })).toBeVisible();
  await page.getByRole("button", { name: "pay", exact: true }).click();
  await expect(page).toHaveURL(/3119\/account/);
  await expect(page.getByRole("button", { name: "Manage billing", exact: true })).toBeVisible();
  const me = await (await page.request.get("/api/auth/me")).json();
  expect(me.user.subscribed).toBe(true);
  await page.getByRole("button", { name: "Manage billing", exact: true }).click();
  await page.getByRole("button", { name: "cancel", exact: true }).click();
  await expect(page).toHaveURL(/3119\/account/);
  expect((await (await page.request.get("/api/auth/me")).json()).user.subscribed).toBe(false);
  await page.getByRole("button", { name: /Log out|Sign out/i }).click();
  await expect.poll(async () => (await (await page.request.get("/api/auth/me")).json()).user).toBeNull();
});

test("password recovery replaces credentials and expired sessions do not grant access", async ({ page, request }) => {
  const email = `reset-${Date.now()}@example.test`;
  await page.request.post("/api/auth/signup", { data: { email, password: "Original-password-123" } });
  await page.goto("/forgot");
  await page.getByLabel(/Email/i).fill(email);
  await page.getByRole("button", { name: /Send/i }).click();
  const mail = await (await request.get(`http://127.0.0.1:8119/__test/mail?email=${encodeURIComponent(email)}`)).json();
  await expect.poll(async () => (await (await request.get(`http://127.0.0.1:8119/__test/mail?email=${encodeURIComponent(email)}`)).json()).token).toBeTruthy();
  const token = mail.token || (await (await request.get(`http://127.0.0.1:8119/__test/mail?email=${encodeURIComponent(email)}`)).json()).token;
  await page.goto(`/reset?token=${token}`);
  await page.getByLabel(/password/i).fill("Replacement-password-123");
  await page.getByRole("button", { name: /Save|Reset|Set/i }).click();
  await expect(page).toHaveURL(/\/account/);
  expect((await page.request.post("/api/auth/login", { data: { email, password: "Original-password-123" } })).status()).toBe(401);
  await page.context().clearCookies();
  await page.context().addCookies([{ name: "caliber_session", value: "expired-test-token", domain: "127.0.0.1", path: "/" }]);
  await page.goto("/account");
  await expect(page.getByRole('main').getByRole('link', { name: 'Log in', exact: true })).toBeVisible();
  expect((await page.request.post("/api/backend/v1/simulations", { data: { game_id: "missing" } })).status()).toBe(402);
});

test("failed login is retryable and mobile pages fit the viewport", async ({ page }) => {
  await page.goto("/login");
  await page.route("**/api/auth/login", route => route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Temporarily unavailable. Try again." }) }));
  await page.getByLabel("Email", { exact: true }).fill("failure@example.test");
  await page.getByLabel("Password", { exact: true }).fill("test-password");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText("Try again");
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeEnabled();
  for (const path of ["/login", "/signup", "/help", "/anytime-td?date=2099-01-01", "/schedule"]) {
    await page.goto(path);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    await expect(page.locator("main")).toBeVisible();
  }
});

test("account outage shows an error rather than a successful empty account", async ({ page }) => {
  await page.route("**/api/auth/me", route => route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Unavailable"}' }));
  await page.goto("/account");
  await expect(page.getByText(/Could not load your account/)).toBeVisible();
});

test("a stalled account request times out and releases the submit button", async ({ page }) => {
  await page.goto("/login");
  await page.route("**/api/auth/login", () => {});
  await page.getByLabel("Email", { exact: true }).fill("timeout@example.test");
  await page.getByLabel("Password", { exact: true }).fill("test-password");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.getByRole("button", { name: "Please wait...", exact: true })).toBeDisabled();
  await expect(page.locator("main").getByRole("alert")).toContainText(/try again/i, { timeout: 25000 });
  await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeEnabled();
});
