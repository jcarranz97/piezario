import { Card } from "@heroui/react";

import { getServerI18n } from "@/i18n/server";

export default async function LoginPage() {
  const { dict } = await getServerI18n();
  const t = dict.login;
  return (
    <Card className="mx-auto max-w-sm">
      <Card.Header>
        <Card.Title>{t.heading}</Card.Title>
      </Card.Header>
      <Card.Content>
        <p className="text-sm text-neutral-600">{t.notYet}</p>
      </Card.Content>
    </Card>
  );
}
