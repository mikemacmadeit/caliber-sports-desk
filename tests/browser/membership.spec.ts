import { expect, test } from "@playwright/test";

const formerMember = { email: "member@example.test", email_verified: true, subscribed: false,
  subscription_status: "canceled", billing_available: true, cancel_at_period_end: false,
  current_period_end: "2099-01-15T12:00:00Z", access_expires_at: "2099-01-15T12:00:00Z" };
const price = { unit_amount: 4250, currency: "usd", interval: "year", interval_count: 1 };

test("checkout reference survives an expired login session", async ({ page }) => {
  const email = `checkout-login-${Date.now()}@example.test`;
  const password = "Membership-test-password-123";
  expect((await page.request.post("/api/auth/signup", { data: { email, password } })).ok()).toBe(true);
  await page.context().clearCookies();
  await page.route("**/api/auth/price", route => route.fulfill({ json: { price } }));
  await page.route("**/api/auth/confirm", route => {
    expect(route.request().postDataJSON()).toEqual({ session_id: "cs_reauthenticate" });
    return route.fulfill({ status: 503, json: { detail: "Try confirmation again shortly." } });
  });
  await page.goto("/account?session_id=cs_reauthenticate");
  await page.getByRole("main").getByRole("link", { name: "Log in", exact: true }).click();
  await expect(page).toHaveURL(/checkout_session_id=cs_reauthenticate/);
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.getByRole("button", { name: "Retry confirmation" })).toBeVisible();
  await expect(page.getByText(email, { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/session_id=cs_reauthenticate/);
});

test("failed checkout confirmation retains its reference and retries without starting another checkout", async ({ page }) => {
  let confirmations = 0;
  let checkouts = 0;
  let user = formerMember;
  await page.route("**/api/auth/me", route => route.fulfill({ json: { user } }));
  await page.route("**/api/auth/price", route => route.fulfill({ json: { price } }));
  await page.route("**/api/auth/checkout", route => { checkouts++; return route.fulfill({ status: 500 }); });
  await page.route("**/api/auth/confirm", route => {
    expect(route.request().postDataJSON()).toEqual({ session_id: "cs_retryable" });
    confirmations++;
    if (confirmations === 1) return route.fulfill({ status: 503, json: { detail: "Payment status is temporarily unavailable." } });
    user = { ...formerMember, subscribed: true, subscription_status: "active" };
    return route.fulfill({ json: { user } });
  });
  await page.goto("/account?checkout=success&session_id=cs_retryable");
  await expect(page.getByRole("heading", { name: "Checkout confirmation pending" })).toBeVisible();
  await expect(page).toHaveURL(/session_id=cs_retryable/);
  await expect(page.getByText(formerMember.email, { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose membership" })).toBeDisabled();
  await page.getByRole("button", { name: "Retry confirmation" }).click();
  await expect(page).toHaveURL(/\/account$/);
  await expect(page.getByText("Active membership", { exact: true })).toBeVisible();
  expect(confirmations).toBe(2);
  expect(checkouts).toBe(0);
});

test("network failure during confirmation preserves the signed-in account and retry action", async ({ page }) => {
  await page.route("**/api/auth/me", route => route.fulfill({ json: { user: formerMember } }));
  await page.route("**/api/auth/price", route => route.fulfill({ json: { price } }));
  await page.route("**/api/auth/confirm", route => route.abort("failed"));
  await page.goto("/account?session_id=cs_network_retry");
  await expect(page.getByRole("button", { name: "Retry confirmation" })).toBeVisible();
  await expect(page.getByText(formerMember.email, { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/session_id=cs_network_retry/);
  await expect(page.getByRole("heading", { name: "Sign in to your account" })).toHaveCount(0);
});

test("scheduled cancellation, payment recovery and former-member checkout have distinct actions", async ({ page }) => {
  let user = { ...formerMember, subscribed: true, subscription_status: "active", cancel_at_period_end: true };
  await page.route("**/api/auth/me", route => route.fulfill({ json: { user } }));
  await page.route("**/api/auth/price", route => route.fulfill({ json: { price } }));
  await page.goto("/account");
  await expect(page.getByText("Cancellation scheduled", { exact: true })).toBeVisible();
  await expect(page.getByText(/Pregame access is available through/)).toContainText("2099");
  await expect(page.getByRole("button", { name: "Choose membership" })).toHaveCount(0);
  user = { ...user, subscribed: false, subscription_status: "past_due", cancel_at_period_end: false };
  await page.reload();
  await expect(page.getByText("Payment needs attention", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Manage billing" })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Choose membership" })).toHaveCount(0);
  user = { ...user, subscription_status: "canceled" };
  await page.reload();
  await expect(page.getByText("Membership ended", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose membership" })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Manage billing" })).toBeEnabled();
});

test("signup displays the configured amount and billing interval without a fallback advertisement", async ({ page }) => {
  await page.route("**/api/auth/price", route => route.fulfill({ json: { price } }));
  await page.goto("/signup");
  await expect(page.getByText(/Membership is \$42.50 USD every year/)).toBeVisible();
  await expect(page.locator("main")).not.toContainText("19.99");
  await page.unroute("**/api/auth/price");
  await page.route("**/api/auth/price", route => route.fulfill({ status: 503, json: { detail: "Price unavailable" } }));
  await page.reload();
  await expect(page.getByText(/Current membership pricing could not be loaded/)).toBeVisible();
  await expect(page.locator("main")).not.toContainText("19.99");
});
