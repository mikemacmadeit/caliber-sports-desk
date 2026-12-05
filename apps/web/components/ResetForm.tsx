"use client";

import { accountFetch } from "@/lib/authClient";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

export function ResetForm() {
  const router = useRouter();
  const params = useSearchParams();
  const token = params.get("token") || "";
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [invalidLink, setInvalidLink] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const res = await accountFetch("/api/auth/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const message = typeof data.detail === "string" ? data.detail : "That did not work.";
        if (/reset link.*(no longer valid|expired|invalid)/i.test(message)) setInvalidLink(true);
        setError(message);
        setPending(false);
        return;
      }
      router.push("/account");
      router.refresh();
    } catch {
      setError("Could not connect. Please try again.");
      setPending(false);
    }
  }

  if (!token || invalidLink) {
    return (
      <section className="plate space-y-4 px-5 py-6">
        <h2 className="text-xl font-medium">{invalidLink ? "This reset link has expired or was already used" : "A reset link is required"}</h2>
        <p role="status" className="text-sm leading-relaxed text-mute">Request a new email, then open its link to choose a password.</p>
        <Link href="/forgot" className="btn-primary">Request a new link</Link>
      </section>
    );
  }

  return (
    <form onSubmit={onSubmit} className="plate w-full space-y-5 px-5 py-6" aria-busy={pending}>
      <label className="block">
        <span className="text-sm font-medium text-paper">New password</span>
        <input
          className="field-input mt-2"
          type={showPassword ? "text" : "password"}
          id="reset-password"
          aria-describedby="reset-password-requirements"
          maxLength={200}
          autoComplete="new-password"
          required
          minLength={8}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      <p id="reset-password-requirements" className="text-sm text-mute">Use 8 to 200 characters.</p>
      <button type="button" aria-controls="reset-password" aria-pressed={showPassword} onClick={() => setShowPassword(!showPassword)} className="min-h-11 text-sm text-gold">{showPassword ? "Hide password" : "Show password"}</button>
      {error ? <p role="alert" className="text-sm text-heat">{error}</p> : null}
      <button
        type="submit"
        disabled={pending || !token}
        className="btn-primary w-full"
      >
        {pending ? "Saving..." : "Save password"}
      </button>
      <p className="text-sm text-mute">
        <Link href="/forgot" className="text-gold">
          Send a new link
        </Link>
      </p>
    </form>
  );
}
