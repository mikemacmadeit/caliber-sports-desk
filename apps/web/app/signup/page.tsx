import { AuthForm } from "@/components/AuthForm";
import { PageHeader } from "@/components/PageHeader";

export const metadata = { title: "Subscribe — Caliber" };

export default function SignupPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        kicker="$19.99 a month"
        title="Subscribe"
        lede="The record is already on the desk, wins and losses included. A subscription opens the next call before kickoff — the side, the prop, and the ticket. $19.99 a month. Cancel any time."
      />
      <AuthForm mode="signup" />
    </div>
  );
}
