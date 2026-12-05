"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AccountMenu } from "@/components/AccountMenu";
import { rememberNavigation } from "@/lib/navHistory";

const GROUPS = [
  {
    label: "Picks",
    items: [
      { href: "/", label: "Today", hint: "Your daily football picks and research" },
      { href: "/schedule", label: "Schedule", hint: "Games in kickoff order" },
      { href: "/best-bets", label: "Published", hint: "Saved spreads and player props" },
      { href: "/ats", label: "Spreads & Moneyline", hint: "Spread and outright winner selections" },
      { href: "/anytime-td", label: "Anytime TD", hint: "Touchdown scorer selections" },
      { href: "/props", label: "Player Props", hint: "Receptions, rushing and receiving" },
      { href: "/parlays", label: "Parlays", hint: "Combined selections for the day" },
    ],
  },
  {
    label: "Our record",
    items: [
      { href: "/track-record", label: "Results", hint: "Published picks and their outcomes" },
    ],
  },
  {
    label: "Research",
    items: [
      { href: "/scenario", label: "Scenario", hint: "Explore changes to expected scores" },
      { href: "/data-quality", label: "Model health", hint: "Data coverage and model diagnostics" },
    ],
  },
];

const NAV = GROUPS.flatMap((group) => group.items);
const ACCOUNT_FORMS = ["/login", "/signup", "/forgot", "/reset", "/verify"];
const SAVED_HREF = "/#saved-selections";

function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const date = searchParams.get("date");
  const search = searchParams.toString();
  const here = NAV.find((item) => isActive(pathname, item.href));
  const accountForm = ACCOUNT_FORMS.includes(pathname);
  const [menuOpen, setMenuOpen] = useState(false);
  const lastLocation = useRef(`${pathname}?${search}`);
  const mobileHeader = useRef<HTMLDivElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);

  // Record during render so a click cannot leave before this page is on the stack.
  if (typeof window !== "undefined" && !["/reset", "/verify"].includes(pathname)) {
    rememberNavigation(search ? `${pathname}?${search}` : pathname);
  }

  useEffect(() => {
    const location = `${pathname}?${search}`;
    if (lastLocation.current !== location) {
      lastLocation.current = location;
      setMenuOpen(false);
    }
  }, [pathname, search]);
  useEffect(() => {
    const root = document.documentElement;
    const header = mobileHeader.current;
    if (accountForm || !header) {
      root.style.setProperty("--nav-offset", "1rem");
      return () => root.style.removeProperty("--nav-offset");
    }
    const measure = () => {
      const height = header.getBoundingClientRect().height;
      header.style.setProperty("--mobile-header-height", `${height}px`);
      root.style.setProperty("--nav-offset", height ? `${height + 16}px` : "1.5rem");
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(header);
    return () => { observer.disconnect(); root.style.removeProperty("--nav-offset"); };
  }, [accountForm]);

  useEffect(() => {
    if (!menuOpen) return;
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !mobileHeader.current?.contains(event.target)) setMenuOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
        menuButton.current?.focus();
      }
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, [menuOpen]);

  // Preserve the selected slate between football pages; Today resets the date.
  function hrefFor(href: string) {
    if (href === "/" || href === "/scenario" || href === "/data-quality") return href;
    const params = new URLSearchParams();
    if (date) params.set("date", date);
    const league = searchParams.get("league");
    if (league) params.set("league", league);
    return params.size ? `${href}?${params}` : href;
  }

  const brand = (
    <>
      <span aria-hidden="true" className="grid h-8 w-8 shrink-0 place-items-center rounded bg-gold font-display text-xl leading-none text-ink-950">C</span>
      <span className="font-display text-2xl uppercase tracking-wide text-paper">Caliber</span>
    </>
  );

  const destinations = (mobile = false) => GROUPS.map((group) => (
    <div key={group.label}>
      <p className="px-3 pb-1 text-xs font-medium text-mute">{group.label}</p>
      <div className="flex flex-col gap-0.5">
        {group.items.map((item) => {
          const active = isActive(pathname, item.href);
          return (
            <Link
              key={item.href}
              href={hrefFor(item.href)}
              aria-current={active ? "page" : undefined}
              onClick={mobile ? () => setMenuOpen(false) : undefined}
              className={`flex min-h-11 flex-col justify-center rounded-md px-3 py-2 transition ${active ? "bg-gold text-ink-950" : "text-paper/80 hover:bg-white/5 hover:text-paper"}`}
            >
              <span className="text-sm font-medium">{item.label}</span>
              {active && !mobile ? <span className="mt-0.5 text-xs leading-relaxed text-ink-950/75">{item.hint}</span> : null}
            </Link>
          );
        })}
      </div>
    </div>
  ));

  return (
    <div className={`min-h-screen min-w-0 ${accountForm ? "account-shell" : "lg:pl-64"}`}>
      {accountForm ? (
        <header className="border-b border-white/10 bg-ink-950/90 pt-[env(safe-area-inset-top)]">
          <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3 sm:px-6">
            <Link href="/" aria-label="Caliber home" className="flex min-h-11 items-center gap-2">{brand}</Link>
            <Link href="/help" className="inline-flex min-h-11 items-center px-3 text-sm text-mute hover:text-paper">Help</Link>
          </div>
        </header>
      ) : (
        <>
          <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col overflow-hidden border-r border-white/10 bg-ink-950/95 backdrop-blur lg:flex">
            <Link href="/" aria-label="Caliber home" className="flex min-h-11 items-center gap-3 px-5 py-6">{brand}</Link>
            <nav aria-label="Main navigation" className="flex flex-1 flex-col gap-5 overflow-y-auto px-3 pb-4">
              {destinations()}
              <Link href={SAVED_HREF} className="flex min-h-11 items-center rounded-md px-3 text-sm font-medium text-paper/80 hover:bg-white/5">Saved selections</Link>
            </nav>
            <div className="border-t border-white/10 px-5 py-4">
              <AccountMenu className="mb-2" />
              <p className="text-xs leading-relaxed text-mute">Research only. Not a sportsbook. NFL and college results are scored separately.</p>
            </div>
          </aside>

          <div ref={mobileHeader} className="app-mobile-header sticky top-0 z-30 border-b border-white/10 bg-ink-950/95 pt-[env(safe-area-inset-top)] backdrop-blur lg:hidden">
            <div className="flex min-h-14 flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4">
              <Link href="/" aria-label="Caliber home" className="flex min-h-11 items-center gap-2">{brand}</Link>
              <AccountMenu compact />
            </div>
            <nav aria-label="Main navigation" className="mobile-primary-nav gap-1 px-3 pb-2">
              <Link href="/" aria-current={pathname === "/" ? "page" : undefined} className={`mobile-nav-link ${pathname === "/" ? "is-current" : ""}`}>Today</Link>
              <Link href={hrefFor("/track-record")} aria-current={pathname === "/track-record" ? "page" : undefined} className={`mobile-nav-link ${pathname === "/track-record" ? "is-current" : ""}`}>Results</Link>
              <Link href={SAVED_HREF} className="mobile-nav-link">Saved</Link>
              <button ref={menuButton} type="button" aria-expanded={menuOpen} aria-controls="mobile-destinations" onClick={() => setMenuOpen(!menuOpen)} className={`mobile-nav-link ${menuOpen || (here && !["/", "/track-record"].includes(here.href)) ? "is-current" : ""}`}>
                {menuOpen ? "Close" : "Menu"}
              </button>
            </nav>
            {menuOpen ? (
              <nav id="mobile-destinations" aria-label="All destinations" className="absolute inset-x-0 top-full max-h-[calc(100dvh-var(--mobile-header-height,7rem))] overflow-y-auto border-b border-white/15 bg-ink-950 px-3 pb-4 pt-3 shadow-xl">
                <div className="grid gap-4 sm:grid-cols-2">{destinations(true)}</div>
                <div className="mt-4 flex flex-wrap gap-3 border-t border-white/10 pt-3">
                  <Link href="/account" className="filter-link" onClick={() => setMenuOpen(false)}>Account</Link>
                  <Link href="/help" className="filter-link" onClick={() => setMenuOpen(false)}>Help</Link>
                  <Link href="/signup" className="filter-link" onClick={() => setMenuOpen(false)}>Membership</Link>
                </div>
              </nav>
            ) : null}
          </div>
        </>
      )}

      <main id="main-content" tabIndex={-1} className={`app-content min-w-0 px-4 pb-[max(1.5rem,env(safe-area-inset-bottom))] pt-5 sm:px-6 sm:pt-6 lg:px-8 lg:pt-8 ${accountForm ? "max-w-2xl" : ""}`}>
        {children}
        <footer className="mt-10 flex flex-wrap items-center gap-x-5 border-t border-white/10 pt-3 text-sm text-mute">
          <Link className="inline-flex min-h-11 items-center hover:text-paper" href="/help">Help</Link>
          <Link className="inline-flex min-h-11 items-center hover:text-paper" href="/privacy">Privacy</Link>
          <Link className="inline-flex min-h-11 items-center hover:text-paper" href="/terms">Terms</Link>
          {accountForm ? <Link className="ml-auto inline-flex min-h-11 items-center text-gold" href="/">Back to Today</Link> : null}
        </footer>
      </main>
    </div>
  );
}
