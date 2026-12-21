"use client";

import {
  Button,
  Card,
  Input,
  Label,
  ListBox,
  Select,
  TextField,
} from "@heroui/react";
import { useState } from "react";

import { updateProfileAction } from "@/actions/auth.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";
import type { Locale, Me } from "@/lib/types";

export function ProfileForm({ user, saved }: { user: Me; saved: boolean }) {
  const { dict } = useI18n();
  const t = dict.account;
  const [state, action, pending] = useFormAction(updateProfileAction);
  const [locale, setLocale] = useState<Locale>(user.preferred_locale);

  return (
    <form onSubmit={action}>
      <input type="hidden" name="preferred_locale" value={locale} />
      <Card>
        <Card.Header>
          <Card.Title>{t.profile}</Card.Title>
        </Card.Header>
        <Card.Content className="flex flex-col gap-4">
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
            <dt className="text-muted">{t.username}</dt>
            <dd>{user.username}</dd>
            <dt className="text-muted">{t.email}</dt>
            <dd>{user.email}</dd>
          </dl>
          <TextField name="display_name" defaultValue={user.display_name ?? ""}>
            <Label>{t.displayName}</Label>
            <Input />
          </TextField>
          <Select
            selectedKey={locale}
            onSelectionChange={(key) => setLocale(String(key) as Locale)}
          >
            <Label>{t.language}</Label>
            <Select.Trigger>
              <Select.Value />
              <Select.Indicator />
            </Select.Trigger>
            <Select.Popover>
              <ListBox>
                {(["es", "en"] as const).map((code) => (
                  <ListBox.Item key={code} id={code} textValue={t.languages[code]}>
                    {t.languages[code]}
                    <ListBox.ItemIndicator />
                  </ListBox.Item>
                ))}
              </ListBox>
            </Select.Popover>
          </Select>
          <FormAlert
            error={state.error}
            success={saved && !state.error ? dict.common.saved : null}
          />
        </Card.Content>
        <Card.Footer>
          <Button type="submit" isDisabled={pending}>
            {dict.common.save}
          </Button>
        </Card.Footer>
      </Card>
    </form>
  );
}
