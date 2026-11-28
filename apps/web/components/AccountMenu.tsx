"use client";

import { accountFetch } from "@/lib/authClient";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

export function AccountMenu({ className = "" }: { className?: string }) {
  const pathname = usePathname();
  const [href, setHref] = useState("/account");
  const [label, setLabel] = useState("Account");
  const [guest, setGuest] = useState(false);
  const [pitch, setPitch] = useState(false);

  useEffect(() => {
    let cancel = false;
    accountFetch("/api/auth/me", { cache: "no-store" })
      .then((res) => { if (!res.ok) throw new Error("Account unavailable"); return res.json(); })
      .then((data) => {
        if (cancel) return;
        if (data.user?.admin) {
          setGuest(false);
          setPitch(false);
          setHref("/account");
          setLabel("Admin");
        } else if (data.user?.subscribed) {
          setGuest(false);
          setPitch(false);
          setHref("/account");
          setLabel("Member");
        } else if (data.user) {
          setGuest(false);
          setPitch(true);
        } else {
          setPitch(false);
          setGuest(true);
        }
      })
      .catch(() => {
        if (!cancel) {
          setGuest(false);
          setPitch(false);
          setHref("/account");
          setLabel("Account unavailable");
        }
      });
    return () => {
      cancel = true;
    };
  }, [pathname]);

  if (pitch) {
    return (
      <Link href="/account" className={`inline-flex min-h-11 items-center bg-gold px-3 font-display text-lg uppercase tracking-wide text-ink-950 ${className}`}>
        Subscribe
      </Link>
    );
  }

  if (guest) {
    return (
      <span className={`flex flex-wrap items-center gap-2 ${className}`}>
        <Link href="/signup" className="inline-flex min-h-11 items-center bg-gold px-3 font-display text-lg uppercase tracking-wide text-ink-950">
          Subscribe
        </Link>
        <Link href="/login" className="inline-flex min-h-11 items-center px-1 font-mono text-[10px] uppercase tracking-[0.22em] text-paper/70">
          Log in
        </Link>
      </span>
    );
  }

  return (
    <Link href={href} className={`inline-flex min-h-11 items-center font-mono text-[10px] uppercase tracking-[0.22em] text-gold ${className}`}>
      {label}
    </Link>
  );
}
