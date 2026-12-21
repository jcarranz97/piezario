"use client";

import { Button, Chip, Dropdown, Label, Table } from "@heroui/react";
import { useCallback, useState, useTransition } from "react";
import { LuEllipsis } from "react-icons/lu";

import { setActiveAction, setRoleAction } from "@/actions/users.action";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import { formatDate } from "@/lib/format";
import type { User } from "@/lib/types";

import { NewUserButton } from "./new-user-button";
import { ResetPasswordDialog } from "./reset-password-dialog";

export function UsersTable({
  users,
  currentUserId,
}: {
  users: User[];
  currentUserId: string;
}) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.admin;
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [resetting, setResetting] = useState<User | null>(null);
  const [pending, startTransition] = useTransition();

  const onCreated = useCallback(
    (name: string) => setNotice(fill(t.created, { name })),
    [t.created],
  );
  const onResetClosed = useCallback(
    (done: boolean) => {
      setResetting(null);
      if (done) setNotice(dict.common.saved);
    },
    [dict.common.saved],
  );

  const run = (fn: () => Promise<{ error: string | null }>) => {
    setError(null);
    setNotice(null);
    startTransition(async () => {
      const result = await fn();
      if (result.error) setError(result.error);
    });
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">{t.heading}</h1>
          <p className="max-w-3xl text-sm text-muted">{t.subheading}</p>
        </div>
        <NewUserButton onCreated={onCreated} />
      </div>

      <FormAlert error={error} success={notice} />

      <Table>
        <Table.ScrollContainer>
          <Table.Content aria-label={t.heading}>
            <Table.Header>
              <Table.Column isRowHeader>{t.username}</Table.Column>
              <Table.Column>{t.email}</Table.Column>
              <Table.Column>{t.role}</Table.Column>
              <Table.Column>{t.status}</Table.Column>
              <Table.Column className="text-end">{dict.common.actions}</Table.Column>
            </Table.Header>
            <Table.Body>
              {users.map((u) => (
                <Table.Row key={u.id} id={u.id}>
                  <Table.Cell>
                    <div className="flex flex-col">
                      <span className="font-medium">
                        {u.display_name || u.username}
                        {u.id === currentUserId && (
                          <span className="ml-2 text-xs text-muted">
                            ({dict.common.you})
                          </span>
                        )}
                      </span>
                      <span className="text-xs text-muted">
                        @{u.username} · {formatDate(u.created_at, { locale, timeZone })}
                      </span>
                    </div>
                  </Table.Cell>
                  <Table.Cell className="text-sm">{u.email}</Table.Cell>
                  <Table.Cell>
                    <Chip size="sm" variant={u.role === "admin" ? "primary" : "soft"}>
                      {t.roles[u.role]}
                    </Chip>
                  </Table.Cell>
                  <Table.Cell>
                    <Chip size="sm" variant={u.active ? "soft" : "tertiary"}>
                      {u.active ? t.active : t.inactive}
                    </Chip>
                  </Table.Cell>
                  <Table.Cell className="text-end">
                    <Dropdown>
                      <Button
                        isIconOnly
                        size="sm"
                        variant="ghost"
                        aria-label={dict.common.actions}
                        isDisabled={pending}
                      >
                        <LuEllipsis aria-hidden />
                      </Button>
                      <Dropdown.Popover>
                        <Dropdown.Menu
                          onAction={(key) => {
                            if (key === "reset") setResetting(u);
                            if (key === "role")
                              run(() =>
                                setRoleAction(
                                  u.id,
                                  u.role === "admin" ? "user" : "admin",
                                ),
                              );
                            if (key === "active")
                              run(() => setActiveAction(u.id, !u.active));
                          }}
                        >
                          <Dropdown.Item id="reset" textValue={t.resetPassword}>
                            <Label>{t.resetPassword}</Label>
                          </Dropdown.Item>
                          <Dropdown.Item
                            id="role"
                            textValue={u.role === "admin" ? t.makeUser : t.makeAdmin}
                          >
                            <Label>{u.role === "admin" ? t.makeUser : t.makeAdmin}</Label>
                          </Dropdown.Item>
                          <Dropdown.Item
                            id="active"
                            textValue={u.active ? t.deactivate : t.activate}
                          >
                            <Label>{u.active ? t.deactivate : t.activate}</Label>
                          </Dropdown.Item>
                        </Dropdown.Menu>
                      </Dropdown.Popover>
                    </Dropdown>
                  </Table.Cell>
                </Table.Row>
              ))}
            </Table.Body>
          </Table.Content>
        </Table.ScrollContainer>
      </Table>

      <ResetPasswordDialog user={resetting} onClose={onResetClosed} />
    </div>
  );
}
