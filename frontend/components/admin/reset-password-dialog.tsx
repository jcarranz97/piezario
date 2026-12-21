"use client";

import {
  Button,
  Description,
  Input,
  Label,
  Modal,
  TextField,
} from "@heroui/react";
import { useEffect } from "react";

import { resetPasswordAction } from "@/actions/users.action";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";
import type { User } from "@/lib/types";

export function ResetPasswordDialog({
  user,
  onClose,
}: {
  user: User | null;
  onClose: (done: boolean) => void;
}) {
  const { dict } = useI18n();
  const t = dict.admin;
  const [state, action, pending] = useFormAction(resetPasswordAction);

  useEffect(() => {
    if (state.ok) onClose(true);
  }, [state, onClose]);

  return (
    <Modal.Backdrop isOpen={user !== null} onOpenChange={(o) => !o && onClose(false)}>
      <Modal.Container>
        <Modal.Dialog className="w-full sm:max-w-[440px]">
          {user && (
            <form onSubmit={action}>
              <input type="hidden" name="user_id" value={user.id} />
              <Modal.Header>
                <Modal.Heading>
                  {fill(t.resetTitle, { name: user.display_name || user.username })}
                </Modal.Heading>
              </Modal.Header>
              <Modal.Body className="flex flex-col gap-4">
                <TextField name="new_password" isRequired autoFocus>
                  <Label>{dict.account.newPassword}</Label>
                  <Input autoComplete="new-password" />
                  <Description>{dict.account.passwordHelp}</Description>
                </TextField>
                <FormAlert error={state.error} />
              </Modal.Body>
              <Modal.Footer>
                <Button
                  type="button"
                  variant="tertiary"
                  onPress={() => onClose(false)}
                >
                  {dict.common.cancel}
                </Button>
                <Button type="submit" isDisabled={pending}>
                  {dict.common.save}
                </Button>
              </Modal.Footer>
            </form>
          )}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
