"use client";

import { accountFetch } from "@/lib/authClient";
import { PageHeader } from "@/components/PageHeader";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

function Verify() {
  const token = useSearchParams().get("token");
  const [message, setMessage] = useState("");
  const [state, setState] = useState<"ready" | "pending" | "success" | "error">("ready");
  async function verify() {
    setState("pending");
    setMessage("");
    try {
      const res = await accountFetch("/api/auth/verify", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
      const data = await res.json();
      setMessage(res.ok ? "Your email is verified. You can now choose or manage your membership." : data.detail || "That link could not be verified.");
      setState(res.ok ? "success" : "error");
      if (res.ok) window.history.replaceState(null, "", "/verify");
    } catch { setMessage("Could not connect. Please try again shortly."); setState("error"); }
  }
  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <PageHeader kicker="Account" title={state === "success" ? "Email verified" : "Verify your email"} lede={state === "success" ? undefined : "Confirm your address to continue setting up your membership."} />
      <section className="plate space-y-4 p-5" aria-busy={state === "pending"}>
        {message ? <p role={state === "error" ? "alert" : "status"} className={`text-sm leading-relaxed ${state === "error" ? "text-heat" : "text-paper"}`}>{message}</p> : null}
        {state === "success" ? <Link href="/account" className="btn-primary">Return to account</Link> : token ? <>
          <button type="button" disabled={state === "pending"} onClick={verify} className="btn-primary">{state === "pending" ? "Verifying..." : "Verify email"}</button>
          {state === "error" ? <p className="text-sm text-mute">If this link has expired, <Link href="/account" className="text-gold underline">request a new email from Account</Link>.</p> : null}
        </> : <>
          <p role="status" className="text-sm leading-relaxed text-mute">Open the verification link from your email. If it is missing or expired, request a new email from your account.</p>
          <Link href="/account" className="btn-primary">Return to account</Link>
        </>}
      </section>
    </div>
  );
}
export default function VerifyPage() { return <Suspense fallback={<p role="status">Loading verification...</p>}><Verify /></Suspense>; }
