"use client";

import { useEffect, useState } from "react";
import { accountFetch } from "@/lib/authClient";

type Price = { unit_amount: number; currency: string; interval: "day" | "week" | "month" | "year"; interval_count: number };

function formatPrice(price: Price): string {
  const formatter = new Intl.NumberFormat("en-US", { style: "currency", currency: price.currency });
  // Stripe treats ISK and UGX amounts as two-decimal values despite their display convention.
  const digits = ["isk", "ugx"].includes(price.currency) ? 2 : (formatter.resolvedOptions().maximumFractionDigits ?? 2);
  const amount = formatter.format(price.unit_amount / 10 ** digits);
  const interval = price.interval_count === 1 ? price.interval : `${price.interval_count} ${price.interval}s`;
  return `${amount} ${price.currency.toUpperCase()} every ${interval}`;
}

export function MembershipPrice() {
  const [label, setLabel] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    let current = true;
    accountFetch("/api/auth/price").then(async response => {
      if (!response.ok) throw new Error("Price unavailable");
      const data = await response.json();
      const price = data.price as Price;
      if (!price || !Number.isInteger(price.unit_amount) || price.unit_amount < 0 || !Number.isInteger(price.interval_count) || price.interval_count < 1 || !["day", "week", "month", "year"].includes(price.interval)) throw new Error("Price unavailable");
      const formatted = formatPrice(price);
      if (current) setLabel(formatted);
    }).catch(() => { if (current) setLabel(null); }).finally(() => { if (current) setLoaded(true); });
    return () => { current = false; };
  }, []);
  return <p className="text-sm leading-relaxed text-mute">
    {label ? `Membership is ${label}. ` : loaded ? "Current membership pricing could not be loaded. " : "Loading membership pricing. "}
    Review the final amount, any taxes or discounts, and payment details at checkout before subscribing.
  </p>;
}
