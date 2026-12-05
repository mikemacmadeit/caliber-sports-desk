"use client";

import { accountFetch } from "@/lib/authClient";

import Link from "next/link";
import { useState } from "react";

export function ForgotForm() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const res = await accountFetch("/api/auth/forgot", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(typeof data.detail === "string" ? data.detail : "That didn’t work.");
        setPending(false);
        return;
      }
      setSent(true);
    } catch {
      setError("Could not connect. Please try again.");
    }
    setPending(false);
  }

  if (sent) {
    return (
      <div className="plate w-full space-y-5 px-5 py-6">
        <div role="status" aria-live="polite"><h2 className="text-xl font-medium">Check your email</h2><p className="mt-2 text-sm text-paper/80">If that email has an account, the reset link is on its way.</p></div>
        <Link href="/login" className="inline-flex min-h-11 items-center font-display text-xl uppercase tracking-wide text-gold">
          Back to log in
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="plate w-full space-y-5 px-5 py-6">
      <label className="block">
        <span className="text-sm font-medium text-paper">Email</span>
        <input
          className="field-input mt-2"
          type="email"
          maxLength={320}
          autoComplete="email"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      {error ? <p role="alert" className="text-sm text-heat">{error}</p> : null}
      <button
        type="submit"
        disabled={pending}
        className="btn-primary w-full"
      >
        {pending ? "Sending..." : "Send reset link"}
      </button>
      <p className="text-sm text-mute">
        <Link href="/login" className="text-gold">
          Back to log in
        </Link>
      </p>
    </form>
  );
}
