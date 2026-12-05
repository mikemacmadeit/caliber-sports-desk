import { AuthForm } from "@/components/AuthForm";
import { PageHeader } from "@/components/PageHeader";

export const metadata = { title: "Log in — Caliber" };

export default function LoginPage() {
  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <PageHeader kicker="Account" title="Log in" lede="Access your membership, saved account details and billing." />
      <AuthForm mode="login" />
    </div>
  );
}
