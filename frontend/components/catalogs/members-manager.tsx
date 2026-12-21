"use client";

import {
  Button,
  Input,
  Label,
  ListBox,
  Select,
  Table,
  TextField,
} from "@heroui/react";
import { useEffect, useRef, useState, useTransition } from "react";
import { LuUserPlus } from "react-icons/lu";

import {
  addMemberAction,
  changeMemberRoleAction,
  removeMemberAction,
} from "@/actions/catalogs.action";
import { RoleChip } from "@/components/catalogs/role-chip";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";
import { displayName, formatDate } from "@/lib/format";
import type { Catalog, Member, MemberRole } from "@/lib/types";

function RoleSelect({
  value,
  onChange,
  name,
  isDisabled,
  label,
}: {
  value: MemberRole;
  onChange: (role: MemberRole) => void;
  name?: string;
  isDisabled?: boolean;
  label: string;
}) {
  const { dict } = useI18n();
  return (
    <Select
      aria-label={label}
      name={name}
      selectedKey={value}
      isDisabled={isDisabled}
      onSelectionChange={(key) => onChange(String(key) as MemberRole)}
      className="min-w-36"
    >
      <Select.Trigger>
        <Select.Value />
        <Select.Indicator />
      </Select.Trigger>
      <Select.Popover>
        <ListBox>
          {(["editor", "owner"] as const).map((role) => (
            <ListBox.Item key={role} id={role} textValue={dict.catalogs.roles[role]}>
              {dict.catalogs.roles[role]}
              <ListBox.ItemIndicator />
            </ListBox.Item>
          ))}
        </ListBox>
      </Select.Popover>
    </Select>
  );
}

function AddMemberForm({ catalog }: { catalog: Catalog }) {
  const { dict } = useI18n();
  const t = dict.members;
  const [state, action, pending] = useFormAction(addMemberAction);
  const [role, setRole] = useState<MemberRole>("editor");
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (state.ok) {
      formRef.current?.reset();
      setRole("editor");
    }
  }, [state]);

  return (
    <form ref={formRef} onSubmit={action} className="flex flex-col gap-3">
      <input type="hidden" name="catalog_id" value={catalog.id} />
      <input type="hidden" name="slug" value={catalog.slug} />
      <input type="hidden" name="role" value={role} />
      <div className="flex flex-wrap items-end gap-3">
        <TextField name="username" isRequired className="min-w-56 flex-1">
          <Label>{t.username}</Label>
          <Input autoComplete="off" />
        </TextField>
        <div className="flex flex-col gap-1">
          <Label>{t.role}</Label>
          <RoleSelect value={role} onChange={setRole} label={t.role} />
        </div>
        <Button type="submit" isDisabled={pending}>
          <LuUserPlus className="size-4" aria-hidden />
          {t.add}
        </Button>
      </div>
      <FormAlert error={state.error} />
    </form>
  );
}

export function MembersManager({
  catalog,
  members,
  currentUserId,
}: {
  catalog: Catalog;
  members: Member[];
  currentUserId: string;
}) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.members;
  const isOwner = catalog.my_role === "owner";
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  const run = (fn: () => Promise<{ error: string | null }>) => {
    setError(null);
    startTransition(async () => {
      const result = await fn();
      if (result?.error) setError(result.error);
    });
  };

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h2 className="text-lg font-semibold">{t.heading}</h2>
        <p className="max-w-3xl text-sm text-muted">{t.subheading}</p>
      </div>

      {isOwner ? (
        <AddMemberForm catalog={catalog} />
      ) : (
        <p className="text-sm text-muted">{t.ownerOnly}</p>
      )}

      <FormAlert error={error} />

      <Table>
        <Table.ScrollContainer>
          <Table.Content aria-label={t.heading}>
            <Table.Header>
              <Table.Column isRowHeader>{t.username}</Table.Column>
              <Table.Column>{t.role}</Table.Column>
              <Table.Column>{t.since}</Table.Column>
              <Table.Column className="text-end">{dict.common.actions}</Table.Column>
            </Table.Header>
            <Table.Body>
              {members.map((m) => {
                const isSelf = m.user_id === currentUserId;
                return (
                  <Table.Row key={m.user_id} id={m.user_id}>
                    <Table.Cell>
                      <span className="font-medium">{displayName(m)}</span>
                      {m.display_name && (
                        <span className="ml-2 text-xs text-muted">@{m.username}</span>
                      )}
                      {isSelf && (
                        <span className="ml-2 text-xs text-muted">
                          ({dict.common.you})
                        </span>
                      )}
                    </Table.Cell>
                    <Table.Cell>
                      {isOwner ? (
                        <RoleSelect
                          value={m.role}
                          label={t.role}
                          isDisabled={pending}
                          onChange={(role) =>
                            run(() =>
                              changeMemberRoleAction(
                                catalog.id,
                                catalog.slug,
                                m.user_id,
                                role,
                              ),
                            )
                          }
                        />
                      ) : (
                        <RoleChip role={m.role} />
                      )}
                    </Table.Cell>
                    <Table.Cell className="text-sm text-muted">
                      {formatDate(m.since, { locale, timeZone })}
                    </Table.Cell>
                    <Table.Cell className="text-end">
                      {isOwner && (
                        <Button
                          size="sm"
                          variant="danger-soft"
                          isDisabled={pending}
                          onPress={() => {
                            const question = isSelf
                              ? t.leaveConfirm
                              : fill(t.removeConfirm, { name: displayName(m) });
                            if (!window.confirm(question)) return;
                            run(() =>
                              removeMemberAction(
                                catalog.id,
                                catalog.slug,
                                m.user_id,
                                isSelf,
                              ),
                            );
                          }}
                        >
                          {dict.common.remove}
                        </Button>
                      )}
                    </Table.Cell>
                  </Table.Row>
                );
              })}
            </Table.Body>
          </Table.Content>
        </Table.ScrollContainer>
      </Table>
    </div>
  );
}
