"use client";

import {
  Button,
  ComboBox,
  Input,
  Label,
  ListBox,
  Select,
  Table,
} from "@heroui/react";
import { useEffect, useState, useTransition } from "react";
import { LuUserPlus } from "react-icons/lu";

import {
  addMemberAction,
  changeMemberRoleAction,
  removeMemberAction,
  searchMemberCandidatesAction,
} from "@/actions/catalogs.action";
import { RoleChip } from "@/components/catalogs/role-chip";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";
import { displayName, formatDate } from "@/lib/format";
import type { Catalog, Member, MemberCandidate, MemberRole } from "@/lib/types";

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

/** Username field that suggests matching users as the owner types. */
function UserPicker({
  catalogId,
  value,
  onChange,
  label,
}: {
  catalogId: string;
  value: string;
  onChange: (value: string) => void;
  label: string;
}) {
  const { dict } = useI18n();
  const [options, setOptions] = useState<MemberCandidate[]>([]);
  // The query the current options answer; "no matches" only once it is.
  const [answered, setAnswered] = useState("");

  useEffect(() => {
    const query = value.trim();
    if (!query) {
      setOptions([]);
      return;
    }
    // Wait for a pause in typing; drop answers to queries since replaced.
    let current = true;
    const timer = setTimeout(async () => {
      const found = await searchMemberCandidatesAction(catalogId, query);
      if (current) {
        setOptions(found);
        setAnswered(query);
      }
    }, 200);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [catalogId, value]);

  return (
    <ComboBox
      allowsCustomValue
      // Results arrive after the keystroke that opens the list; without
      // this it would refuse to open while still empty, and stay shut.
      allowsEmptyCollection
      isRequired
      menuTrigger="input"
      inputValue={value}
      onInputChange={onChange}
      onSelectionChange={(key) => {
        if (key !== null) onChange(String(key));
      }}
      items={options}
      className="min-w-56 flex-1"
    >
      <Label>{label}</Label>
      <ComboBox.InputGroup>
        <Input autoComplete="off" />
      </ComboBox.InputGroup>
      <ComboBox.Popover>
        <ListBox
          renderEmptyState={() =>
            answered === value.trim() ? (
              <p className="px-3 py-2 text-sm text-muted">{dict.members.noMatches}</p>
            ) : null
          }
        >
          {(item: MemberCandidate) => (
            <ListBox.Item id={item.username} textValue={item.username}>
              <span className="font-medium">{item.display_name || item.username}</span>
              {item.display_name && (
                <span className="ml-2 text-xs text-muted">@{item.username}</span>
              )}
            </ListBox.Item>
          )}
        </ListBox>
      </ComboBox.Popover>
    </ComboBox>
  );
}

function AddMemberForm({ catalog }: { catalog: Catalog }) {
  const { dict } = useI18n();
  const t = dict.members;
  const [state, action, pending] = useFormAction(addMemberAction);
  const [role, setRole] = useState<MemberRole>("editor");
  const [username, setUsername] = useState("");

  useEffect(() => {
    if (state.ok) {
      setUsername("");
      setRole("editor");
    }
  }, [state]);

  return (
    <form onSubmit={action} className="flex flex-col gap-3">
      <input type="hidden" name="catalog_id" value={catalog.id} />
      <input type="hidden" name="slug" value={catalog.slug} />
      <input type="hidden" name="role" value={role} />
      <input type="hidden" name="username" value={username} />
      <div className="flex flex-wrap items-end gap-3">
        <UserPicker
          catalogId={catalog.id}
          value={username}
          onChange={setUsername}
          label={t.username}
        />
        <div className="flex flex-col gap-1">
          <Label>{t.role}</Label>
          <RoleSelect value={role} onChange={setRole} label={t.role} />
        </div>
        <Button type="submit" isDisabled={pending || !username.trim()}>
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
