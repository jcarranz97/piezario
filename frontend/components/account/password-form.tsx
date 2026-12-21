"use client";

import { Button, Card, Description, Input, Label, TextField } from "@heroui/react";
import { useEffect, useRef } from "react";

import { changePasswordAction } from "@/actions/auth.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";

export function PasswordForm() {
  const { dict } = useI18n();
  const t = dict.account;
  const [state, action, pending] = useFormAction(changePasswordAction);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (state.ok) formRef.current?.reset();
  }, [state]);

  return (
    <form ref={formRef} onSubmit={action}>
      <Card>
        <Card.Header>
          <Card.Title>{t.passwordHeading}</Card.Title>
        </Card.Header>
        <Card.Content className="flex flex-col gap-4">
          <TextField name="current_password" type="password" isRequired>
            <Label>{t.currentPassword}</Label>
            <Input autoComplete="current-password" />
          </TextField>
          <TextField name="new_password" type="password" isRequired>
            <Label>{t.newPassword}</Label>
            <Input autoComplete="new-password" />
            <Description>{t.passwordHelp}</Description>
          </TextField>
          <TextField name="confirm_password" type="password" isRequired>
            <Label>{t.confirmPassword}</Label>
            <Input autoComplete="new-password" />
          </TextField>
          <FormAlert
            error={state.error}
            success={state.ok ? t.passwordChanged : null}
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
