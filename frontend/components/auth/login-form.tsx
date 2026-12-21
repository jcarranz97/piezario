"use client";

import { Button, Input, Label, TextField } from "@heroui/react";

import { loginAction } from "@/actions/auth.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";

export function LoginForm({ next }: { next: string }) {
  const { dict } = useI18n();
  const t = dict.login;
  const [state, action, pending] = useFormAction(loginAction);

  return (
    <form onSubmit={action} className="flex flex-col gap-4">
      <input type="hidden" name="next" value={next} />
      <TextField name="login" isRequired autoFocus>
        <Label>{t.login}</Label>
        <Input autoComplete="username" />
      </TextField>
      <TextField name="password" type="password" isRequired>
        <Label>{t.password}</Label>
        <Input autoComplete="current-password" />
      </TextField>
      <FormAlert error={state.error} />
      <Button type="submit" isDisabled={pending} fullWidth>
        {t.submit}
      </Button>
    </form>
  );
}
