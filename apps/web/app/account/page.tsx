"use client";

import { accountFetch } from "@/lib/authClient";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { PageHeader } from "@/components/PageHeader";
import { MembershipPrice } from "@/components/MembershipPrice";
import { membershipState, type MembershipAccount } from "@/lib/membership";

type User = MembershipAccount & {
  email: string;
  email_verified?: boolean;
};

export default function AccountPage() {
  return (
    <Suspense fallback={<p className="text-sm text-mute">Loading the account.</p>}>
      <AccountPanel />
    </Suspense>
  );
}

function AccountPanel() {
  const params = useSearchParams();
  const router = useRouter();
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [deletePassword, setDeletePassword] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const [confirmation, setConfirmation] = useState<"checking" | "failed" | null>(null);
  const [confirmationError, setConfirmationError] = useState("");
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const sessionId = params.get("session_id");

  const confirmPayment = useCallback(async (checkoutId: string, isCurrent: () => boolean = () => true) => {
    setConfirmation("checking");
    setConfirmationError("");
    try {
      const res = await accountFetch("/api/auth/confirm", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: checkoutId }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.user) throw new Error(typeof data.detail === "string" ? data.detail : "Could not confirm your checkout yet.");
      if (!isCurrent()) return;
      setUser(data.user);
      setConfirmation(null);
      setNotice("Checkout confirmed. Your current membership status is shown below.");
      router.replace("/account");
    } catch (failure) {
      if (!isCurrent()) return;
      setConfirmation("failed");
      setConfirmationError(failure instanceof Error ? failure.message : "Could not confirm your checkout yet.");
    }
  }, [router]);

  useEffect(() => {
    let cancel = false;
    setLoadFailed(false);
    setError(null);
    (async () => {
      const res = await accountFetch("/api/auth/me", { cache: "no-store" });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data || !("user" in data)) throw new Error("Account unavailable");
      if (cancel) return;
      const current = data.user as User | null;
      setUser(current);
      if (sessionId && current) await confirmPayment(sessionId, () => !cancel);
    })().catch(() => { if (!cancel) { setError("Could not load your account. Please try again."); setLoadFailed(true); } });
    return () => {
      cancel = true;
    };
  }, [sessionId, confirmPayment, loadAttempt]);

  async function accountAction(action: "verification" | "delete") {
    setPending(true); setError(null); setNotice("");
    try {
      const res = await accountFetch(`/api/auth/${action}`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(action === "delete" ? { password: deletePassword } : {}) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Please try again.");
      if (action === "delete") { router.push("/"); router.refresh(); }
      else setNotice("Verification email sent. Open it to confirm your address.");
    } catch (error) { setError(error instanceof Error ? error.message : "Please try again."); }
    finally { setPending(false); }
  }

  async function openBilling(path: string) {
    setPending(true);
    setError(null);
    try {
      const res = await accountFetch(path, { method: "POST", signal: AbortSignal.timeout(20000) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.url) throw new Error(typeof data.detail === "string" ? data.detail : "Billing is temporarily unavailable.");
      window.location.href = data.url;
    } catch (error) {
      setError(error instanceof Error ? error.message : "Please try again.");
    } finally { setPending(false); }
  }
  const startCheckout = () => openBilling("/api/auth/checkout");
  const openPortal = () => openBilling("/api/auth/portal");

  async function logout() {
    try {
      const res = await accountFetch("/api/auth/logout", { method: "POST" });
      if (!res.ok) throw new Error("Could not log out. Please try again.");
      router.push("/");
      router.refresh();
    } catch { setError("Could not log out. Please try again."); }
  }

  const membership = user ? membershipState(user) : null;
  const billingBusy = pending || confirmation !== null;

  return (
    <div className="mx-auto w-full max-w-2xl space-y-6">
      <PageHeader kicker="Your profile" title="Account" lede="Manage membership, email, security and billing." />
      {error ? <p role="alert" className="text-sm text-heat">{error}</p> : null}
      {notice ? <p role="status" className="plate p-4 text-sm">{notice}</p> : null}
      {loadFailed ? <button type="button" className="btn-primary" onClick={() => setLoadAttempt(attempt => attempt + 1)}>Retry loading account</button> : null}
      {user === undefined && !loadFailed ? <p role="status" className="text-sm text-mute">Loading your account...</p> : null}
      {confirmation === "checking" ? <p role="status" className="plate p-4 text-sm">Confirming your checkout...</p> : null}
      {confirmation === "failed" ? <section className="plate space-y-3 p-5">
        <h2 className="text-lg font-medium">Checkout confirmation pending</h2>
        <p role="alert" className="text-sm text-heat">{confirmationError}</p>
        <p className="text-sm text-mute">Your checkout reference is saved in this page address. Retry confirmation to check the payment before starting another checkout.</p>
        <button type="button" className="btn-primary" onClick={() => sessionId && confirmPayment(sessionId)}>Retry confirmation</button>
      </section> : null}
      {user === null ? (
        <section className="plate space-y-4 p-5">
          <h2 className="text-xl font-medium">Sign in to your account</h2>
          <p className="text-sm text-mute">Manage your membership or create an account to get started.</p>
          {sessionId ? <p className="text-sm text-mute">Log in to the account used at checkout to confirm your payment.</p> : null}
          <div className="flex flex-wrap gap-3">
            <Link href={sessionId ? `/login?checkout_session_id=${encodeURIComponent(sessionId)}` : "/login"} className="btn-primary">Log in</Link>
            <Link href="/signup" className="inline-flex min-h-11 items-center px-4 text-sm text-gold">Create account</Link>
          </div>
        </section>
      ) : null}
      {user ? (
        <div className="space-y-4">
          <section className="plate space-y-3 p-5">
            <h2 className="font-display text-2xl uppercase">Membership</h2>
            <p className="text-lg font-medium">{membership?.title}</p>
            <p className="text-sm leading-relaxed text-mute">
              {membership?.detail}
            </p>
          </section>
          <section className="plate space-y-3 p-5">
            <h2 className="font-display text-2xl uppercase">Email and security</h2>
            <p className="break-all text-sm">{user.email}</p>
            <p className="text-sm text-mute">{user.email_verified ? "Email verified" : "Email not verified"}</p>
            {!user.email_verified && !user.admin ? <div className="space-y-2 text-sm"><p>Verify your email before choosing a membership.</p><button type="button" disabled={pending} onClick={() => accountAction("verification")} className="btn-primary">Send verification email</button></div> : null}
            <div className="flex flex-wrap gap-3">
              <Link href="/forgot" className="inline-flex min-h-11 items-center text-sm text-gold">Reset password</Link>
              <button type="button" onClick={logout} disabled={pending} className="min-h-11 px-3 text-sm text-paper">Log out</button>
            </div>
          </section>
          {!user.admin ? <section className="plate space-y-3 p-5">
            <h2 className="font-display text-2xl uppercase">Billing</h2>
            {membership?.canChoose ? <MembershipPrice /> : null}
            {user.billing_available ? <p className="text-sm leading-relaxed text-mute">Review payments, renewal settings, and cancellation options in the billing portal.</p> : null}
            <div className="flex flex-wrap gap-3">
              {membership?.canChoose ? <button type="button" onClick={startCheckout} disabled={billingBusy || !user.email_verified} className="btn-primary">Choose membership</button> : null}
              {user.billing_available ? <button type="button" onClick={openPortal} disabled={pending || confirmation === "checking"} className="btn-primary">Manage billing</button> : null}
            </div>
            {membership?.canChoose && !user.email_verified ? <p className="text-sm text-mute">Verify your email to continue to checkout.</p> : null}
            {!membership?.canChoose && !user.billing_available ? <p className="text-sm text-mute">Billing details could not be confirmed. Refresh this page to check again.</p> : null}
          </section> : null}
          <details className="plate p-5 text-sm">
            <summary className="min-h-11 cursor-pointer content-center font-medium">Delete account</summary>
            <p className="mt-3 leading-relaxed text-mute">This removes your login and contact details. Billing audit records remain. Cancel any renewing subscription in Billing first.</p>
            <form onSubmit={(event) => { event.preventDefault(); accountAction("delete"); }} className="mt-4 space-y-3">
              <label className="block font-medium">Confirm your password<input className="field-input mt-2" type="password" required maxLength={200} autoComplete="current-password" value={deletePassword} onChange={event => setDeletePassword(event.target.value)} /></label>
              <button type="submit" disabled={billingBusy} className="min-h-11 rounded border border-red-400 px-4 text-red-300 disabled:opacity-60">Permanently remove my account access</button>
            </form>
          </details>
        </div>
      ) : null}
    </div>
  );
}
