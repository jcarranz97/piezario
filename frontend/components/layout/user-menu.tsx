"use client";

import { Button, Dropdown, Label } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useRef } from "react";
import { LuFolderTree, LuLayers, LuLogOut, LuUser, LuUsers } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

const ROUTES: Record<string, string> = {
  catalogs: "/catalogs",
  account: "/settings/account",
  users: "/admin/users",
  slicers: "/admin/slicers",
};

export function UserMenu({
  username,
  displayName,
  isAdmin,
}: {
  username: string;
  displayName: string | null;
  isAdmin: boolean;
}) {
  const { dict } = useI18n();
  const router = useRouter();
  const logoutForm = useRef<HTMLFormElement>(null);

  return (
    <>
      <form ref={logoutForm} action="/logout" method="post" className="hidden" />
      <Dropdown>
        <Button variant="ghost" size="sm" aria-label={dict.nav.menu}>
          <LuUser className="size-4" aria-hidden />
          {displayName || username}
        </Button>
        <Dropdown.Popover className="min-w-[220px]">
          <div className="border-b border-separator px-3 py-2">
            <p className="text-sm font-medium">{username}</p>
            {displayName && <p className="text-xs text-muted">{displayName}</p>}
          </div>
          <Dropdown.Menu
            onAction={(key) => {
              if (key === "logout") logoutForm.current?.requestSubmit();
              else router.push(ROUTES[String(key)]);
            }}
          >
            <Dropdown.Item id="catalogs" textValue={dict.nav.myCatalogs}>
              <LuFolderTree aria-hidden />
              <Label>{dict.nav.myCatalogs}</Label>
            </Dropdown.Item>
            <Dropdown.Item id="account" textValue={dict.nav.account}>
              <LuUser aria-hidden />
              <Label>{dict.nav.account}</Label>
            </Dropdown.Item>
            {isAdmin ? (
              <Dropdown.Item id="users" textValue={dict.nav.users}>
                <LuUsers aria-hidden />
                <Label>{dict.nav.users}</Label>
              </Dropdown.Item>
            ) : null}
            {isAdmin ? (
              <Dropdown.Item id="slicers" textValue={dict.nav.slicers}>
                <LuLayers aria-hidden />
                <Label>{dict.nav.slicers}</Label>
              </Dropdown.Item>
            ) : null}
            <Dropdown.Item id="logout" textValue={dict.nav.signOut}>
              <LuLogOut aria-hidden />
              <Label>{dict.nav.signOut}</Label>
            </Dropdown.Item>
          </Dropdown.Menu>
        </Dropdown.Popover>
      </Dropdown>
    </>
  );
}
