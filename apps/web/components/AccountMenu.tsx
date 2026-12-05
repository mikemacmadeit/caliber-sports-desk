"use client";

import { accountFetch } from "@/lib/authClient";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

export function AccountMenu({ className = "", compact = false }: { className?: string; compact?: boolean }) {
  const pathname = usePathname();
  const [label, setLabel] = useState("Account");
  const [guest, setGuest] = useState(false);
  const [pitch, setPitch] = useState(false);

  useEffect(() => {
    let cancel = false;
    accountFetch("/api/auth/me", { cache: "no-store" })
      .then((res) => { if (!res.ok) throw new Error("Account unavailable"); return res.json(); })
      .then((data) => {
        if (cancel) return;
        setGuest(!data.user);
        setPitch(!!data.user && !data.user.subscribed && !data.user.admin);
        setLabel(data.user?.admin ? "Account · Admin" : data.user?.subscribed ? "Account · Member" : "Account");
      })
      .catch(() => {
        if (!cancel) {
          setGuest(false);
          setPitch(false);
          setLabel("Account unavailable");
        }
      });
    return () => { cancel = true; };
  }, [pathname]);

  if (compact) {
    return <Link href={guest ? "/login" : "/account"} aria-label={guest ? "Log in to your account" : label} className={`inline-flex min-h-11 items-center rounded-md px-3 text-sm font-medium text-paper/85 hover:bg-white/5 hover:text-paper ${className}`}>{guest ? "Log in" : "Account"}</Link>;
  }

  if (pitch) {
    return <Link href="/account" className={`btn-primary ${className}`}>Membership</Link>;
  }

  if (guest) {
    return (
      <span className={`flex flex-wrap items-center gap-2 ${className}`}>
        <Link href="/signup" className="btn-primary">Create account</Link>
        <Link href="/login" className="inline-flex min-h-11 items-center px-2 text-sm text-paper/80 hover:text-paper">Log in</Link>
      </span>
    );
  }

  return <Link href="/account" className={`inline-flex min-h-11 items-center text-sm font-medium text-gold ${className}`}>{label}</Link>;
}
