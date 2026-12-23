import { ApiTokens } from "@/components/account/api-tokens";
import { PasswordForm } from "@/components/account/password-form";
import { ProfileForm } from "@/components/account/profile-form";
import { getServerI18n } from "@/i18n/server";
import { requireSession } from "@/lib/session";
import { getTokens } from "@/lib/versions.api";

export const dynamic = "force-dynamic";

export default async function AccountPage({
  searchParams,
}: {
  searchParams: Promise<{ saved?: string }>;
}) {
  const [{ user, token }, { dict }, { saved }] = await Promise.all([
    requireSession(),
    getServerI18n(),
    searchParams,
  ]);
  const tokens = await getTokens(token);
  return (
    <div className="flex max-w-xl flex-col gap-6">
      <h1 className="text-2xl font-semibold">{dict.account.heading}</h1>
      <ProfileForm user={user} saved={saved === "1"} />
      <PasswordForm />
      <ApiTokens tokens={tokens} />
    </div>
  );
}
