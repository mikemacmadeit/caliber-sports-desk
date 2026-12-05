export type MembershipAccount = {
  subscribed: boolean;
  subscription_status: string;
  admin?: boolean;
  billing_available?: boolean;
  current_period_end?: string | null;
  cancel_at_period_end?: boolean | null;
  cancel_at?: string | null;
  access_expires_at?: string | null;
};

function dateLabel(raw?: string | null): string | null {
  if (!raw || !Number.isFinite(Date.parse(raw))) return null;
  return new Date(raw).toLocaleString("en-US", { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
}

export function membershipState(user: MembershipAccount) {
  const status = user.subscription_status;
  const end = dateLabel(user.access_expires_at ?? user.current_period_end);
  const cancellation = dateLabel(user.cancel_at) ?? (user.cancel_at_period_end ? dateLabel(user.current_period_end) : null);
  const hasSubscription = ["active", "trialing", "past_due", "unpaid", "incomplete", "paused"].includes(status);
  const canChoose = !user.admin && !user.subscribed && !hasSubscription;
  if (user.admin) return { title: "Admin access", detail: "Your account has access to all picks.", canChoose };
  if (["past_due", "unpaid", "incomplete"].includes(status)) return {
    title: status === "incomplete" ? "Payment incomplete" : "Payment needs attention",
    detail: `Pregame access is not active. Open Billing to review the payment and recovery options.${cancellation ? ` Cancellation is scheduled for ${cancellation}.` : ""}`,
    canChoose,
  };
  if (status === "paused") return { title: "Membership paused", detail: "Pregame access is not active. Open Billing to review your subscription.", canChoose };
  if (user.subscribed) {
    if (user.cancel_at_period_end || user.cancel_at) return {
      title: "Cancellation scheduled",
      detail: `${cancellation ? `Cancellation is scheduled for ${cancellation}.` : "Check Billing for the cancellation date."} ${end ? `Pregame access is available through ${end}.` : "Check Billing for your access end date."}`,
      canChoose,
    };
    const timing = user.cancel_at_period_end === false && end
      ? `${status === "trialing" ? "Your trial ends" : "Your next renewal is scheduled"} ${end}.`
      : `${end ? `Current pregame access runs through ${end}. ` : ""}Check Billing for renewal settings.`;
    return { title: status === "trialing" ? "Trial membership" : "Active membership", detail: `You can view picks before kickoff. ${timing}`, canChoose };
  }
  if (["active", "trialing"].includes(status)) return { title: "Membership access expired", detail: `${end ? `The recorded access period ended ${end}. ` : "A current access period could not be confirmed. "}Open Billing to check the subscription and payment status.`, canChoose };
  if (["canceled", "incomplete_expired"].includes(status)) return { title: "Membership ended", detail: "Pregame access is not active. You can choose a new membership. Finished results remain available.", canChoose };
  return { title: "No active membership", detail: "Verify your email, then choose a membership to view picks before kickoff. Finished results remain available.", canChoose };
}
