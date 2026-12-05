"use client";

import { useEffect, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { pageLabel, previousPage } from "@/lib/navHistory";

export function BackLink() {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const href = search ? `${pathname}?${search}` : pathname;
  const [previous, setPrevious] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setPrevious(previousPage(href));
    setReady(true);
  }, [href]);

  const label = previous ? pageLabel(previous) : ready ? "Today" : "Back";

  return (
    <button
      type="button"
      aria-label={label === "Back" ? "Go back" : `Back to ${label}`}
      onClick={() => {
        if (previous) {
          router.back();
          return;
        }
        router.push("/");
      }}
      className="-ml-2 inline-flex min-h-11 items-center gap-2 rounded-md px-2 text-sm font-medium text-mute hover:bg-white/5 hover:text-gold"
    >
      <span aria-hidden="true">←</span> {label}
    </button>
  );
}
