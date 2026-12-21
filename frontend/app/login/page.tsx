import { Card } from "@heroui/react";
import { redirect } from "next/navigation";

import { LoginForm } from "@/components/auth/login-form";
import { getServerI18n } from "@/i18n/server";
import { getCurrentUser } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string }>;
}) {
  const [{ dict }, user, { next }] = await Promise.all([
    getServerI18n(),
    getCurrentUser(),
    searchParams,
  ]);
  if (user) redirect("/");
  const t = dict.login;

  return (
    <div className="flex justify-center pt-10">
      <Card className="w-full max-w-sm">
        <Card.Header>
          <Card.Title>{t.heading}</Card.Title>
          <Card.Description>{t.subheading}</Card.Description>
        </Card.Header>
        <Card.Content>
          <LoginForm next={next ?? "/"} />
        </Card.Content>
        <Card.Footer>
          <p className="text-xs text-muted">{t.noAccount}</p>
        </Card.Footer>
      </Card>
    </div>
  );
}
