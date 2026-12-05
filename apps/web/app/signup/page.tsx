import { AuthForm } from "@/components/AuthForm";
import { PageHeader } from "@/components/PageHeader";
import { MembershipPrice } from "@/components/MembershipPrice";

export const metadata = { title: "Create account - Caliber" };

export default function SignupPage() {
  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <PageHeader kicker="Account - Step 1 of 3" title="Create account" lede="Create your login, verify your email, then choose a membership." />
      <ol className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-mute" aria-label="Membership setup">
        <li aria-current="step" className="text-gold">1. Create account</li>
        <li>2. Verify email</li>
        <li>3. Choose membership</li>
      </ol>
      <AuthForm mode="signup" />
      <MembershipPrice />
    </div>
  );
}
