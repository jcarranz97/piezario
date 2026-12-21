"use client";

import {
  Button,
  Description,
  FieldError,
  Input,
  Label,
  ListBox,
  Modal,
  Select,
  TextField,
} from "@heroui/react";
import { useEffect, useState } from "react";
import { LuUserPlus } from "react-icons/lu";

import { createUserAction } from "@/actions/users.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";
import type { PlatformRole } from "@/lib/types";

export function NewUserButton({ onCreated }: { onCreated: (name: string) => void }) {
  const { dict } = useI18n();
  const t = dict.admin;
  const [open, setOpen] = useState(false);
  const [role, setRole] = useState<PlatformRole>("user");
  const [state, action, pending] = useFormAction(createUserAction);
  // Cleared on the next edit: an invalid field blocks native submit.
  const [editedAfter, setEditedAfter] = useState<number | undefined>();
  const usernameError =
    state.stamp !== editedAfter ? state.fields?.username : undefined;

  useEffect(() => {
    if (state.ok) {
      setOpen(false);
      setRole("user");
      onCreated(state.data?.username ?? "");
    }
  }, [state, onCreated]);

  return (
    <>
      <Button onPress={() => setOpen(true)}>
        <LuUserPlus className="size-4" aria-hidden />
        {t.new}
      </Button>
      <Modal.Backdrop isOpen={open} onOpenChange={setOpen}>
        <Modal.Container>
          <Modal.Dialog className="w-full sm:max-w-[520px]">
            <form onSubmit={action}>
              <input type="hidden" name="role" value={role} />
              <Modal.Header>
                <Modal.Heading>{t.new}</Modal.Heading>
              </Modal.Header>
              <Modal.Body className="flex flex-col gap-4">
                <TextField
                  name="username"
                  isRequired
                  isInvalid={Boolean(usernameError)}
                  onChange={() => setEditedAfter(state.stamp)}
                >
                  <Label>{t.username}</Label>
                  <Input autoComplete="off" />
                  <Description>{t.usernameHelp}</Description>
                  <FieldError>{usernameError}</FieldError>
                </TextField>
                <TextField name="email" type="email" isRequired>
                  <Label>{t.email}</Label>
                  <Input autoComplete="off" />
                </TextField>
                <TextField name="display_name">
                  <Label>
                    {t.displayName}{" "}
                    <span className="text-muted">({dict.common.optional})</span>
                  </Label>
                  <Input autoComplete="off" />
                </TextField>
                <TextField name="password" isRequired>
                  <Label>{t.password}</Label>
                  <Input autoComplete="new-password" />
                  <Description>{dict.account.passwordHelp}</Description>
                </TextField>
                <Select
                  selectedKey={role}
                  onSelectionChange={(key) => setRole(String(key) as PlatformRole)}
                >
                  <Label>{t.role}</Label>
                  <Select.Trigger>
                    <Select.Value />
                    <Select.Indicator />
                  </Select.Trigger>
                  <Select.Popover>
                    <ListBox>
                      {(["user", "admin"] as const).map((r) => (
                        <ListBox.Item key={r} id={r} textValue={t.roles[r]}>
                          {t.roles[r]}
                          <ListBox.ItemIndicator />
                        </ListBox.Item>
                      ))}
                    </ListBox>
                  </Select.Popover>
                </Select>
                <FormAlert error={state.error} />
              </Modal.Body>
              <Modal.Footer>
                <Button
                  type="button"
                  variant="tertiary"
                  onPress={() => setOpen(false)}
                >
                  {dict.common.cancel}
                </Button>
                <Button type="submit" isDisabled={pending}>
                  {dict.common.create}
                </Button>
              </Modal.Footer>
            </form>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </>
  );
}
