"use client";

import { accountFetch } from "@/lib/authClient";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const signup = mode === "signup";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const res = await accountFetch(signup ? "/api/auth/signup" : "/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(typeof data.detail === "string" ? data.detail : "That didn’t work.");
        setPending(false);
        return;
      }
      const checkoutId = !signup && typeof window !== "undefined"
        ? new URLSearchParams(window.location.search).get("checkout_session_id") : null;
      // Only carry a checkout reference to this fixed local route; never accept a redirect URL.
      router.push(checkoutId && checkoutId.length <= 256 ? `/account?session_id=${encodeURIComponent(checkoutId)}` : "/account");
      router.refresh();
    } catch {
      setError("Could not connect. Please try again.");
      setPending(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="plate w-full space-y-5 px-5 py-6" aria-busy={pending}>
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
      <label className="block">
        <span className="text-sm font-medium text-paper">Password</span>
        <input
          className="field-input mt-2"
          type={showPassword ? "text" : "password"}
          id="account-password"
          aria-describedby={signup ? "password-requirements" : undefined}
          maxLength={200}
          autoComplete={signup ? "new-password" : "current-password"}
          required
          minLength={signup ? 8 : undefined}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" aria-controls="account-password" aria-pressed={showPassword} onClick={() => setShowPassword(!showPassword)} className="min-h-11 text-sm text-gold">
          {showPassword ? "Hide password" : "Show password"}
        </button>
        {!signup ? <Link href="/forgot" className="inline-flex min-h-11 items-center text-sm text-gold">Forgot password?</Link> : null}
      </div>
      {signup ? <p id="password-requirements" className="text-sm text-mute">Use 8 to 200 characters. You will verify your email before choosing a membership.</p> : null}
      {error ? <p role="alert" className="text-sm text-heat">{error}</p> : null}
      <button
        type="submit"
        disabled={pending}
        className="btn-primary w-full"
      >
        {pending ? "Please wait..." : signup ? "Create account" : "Log in"}
      </button>
      <p className="text-sm text-mute">
        {signup ? (
          <>
            Already have an account?{" "}
            <Link href="/login" className="text-gold">
              Log in
            </Link>
          </>
        ) : (
          <>
            New here?{" "}
            <Link href="/signup" className="text-gold">
              Create an account
            </Link>

          </>
        )}
      </p>
    </form>
  );
}
