"use client";

import { Chip } from "@heroui/react";

import { useI18n } from "@/i18n/provider";
import type { MemberRole } from "@/lib/types";

export function RoleChip({ role }: { role: MemberRole }) {
  const { dict } = useI18n();
  return (
    <Chip size="sm" variant={role === "owner" ? "primary" : "soft"}>
      {dict.catalogs.roles[role]}
    </Chip>
  );
}
