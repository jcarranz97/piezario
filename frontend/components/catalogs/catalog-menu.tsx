"use client";

import { Button, Dropdown, Label } from "@heroui/react";
import { useRouter } from "next/navigation";
import { LuCircleDollarSign, LuRefreshCw, LuSettings, LuUsers } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

/**
 * Catalog administration — sync, members, rates, settings — behind one button,
 * so the everyday view is just the projects.
 */
export function CatalogMenu({ slug, synced }: { slug: string; synced: boolean }) {
  const { dict } = useI18n();
  const t = dict.catalog;
  const router = useRouter();
  return (
    <Dropdown>
      <Button variant="ghost" size="sm" isIconOnly aria-label={t.manage}>
        <LuSettings className="size-4" aria-hidden />
      </Button>
      <Dropdown.Popover className="min-w-[200px]">
        <Dropdown.Menu onAction={(key) => router.push(`/${slug}/${String(key)}`)}>
          {synced ? (
            <Dropdown.Item id="sync" textValue={t.tabs.sync}>
              <LuRefreshCw aria-hidden />
              <Label>{t.tabs.sync}</Label>
            </Dropdown.Item>
          ) : null}
          <Dropdown.Item id="members" textValue={t.tabs.members}>
            <LuUsers aria-hidden />
            <Label>{t.tabs.members}</Label>
          </Dropdown.Item>
          <Dropdown.Item id="rates" textValue={t.tabs.rates}>
            <LuCircleDollarSign aria-hidden />
            <Label>{t.tabs.rates}</Label>
          </Dropdown.Item>
          <Dropdown.Item id="settings" textValue={t.tabs.settings}>
            <LuSettings aria-hidden />
            <Label>{t.tabs.settings}</Label>
          </Dropdown.Item>
        </Dropdown.Menu>
      </Dropdown.Popover>
    </Dropdown>
  );
}
