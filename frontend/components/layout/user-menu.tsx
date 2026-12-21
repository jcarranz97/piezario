"use client";

import { Button, Dropdown, Label } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useRef } from "react";
import { LuLogOut, LuUser } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

export function UserMenu({
  username,
  displayName,
}: {
  username: string;
  displayName: string | null;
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
        <Dropdown.Popover className="min-w-[200px]">
          <Dropdown.Menu
            onAction={(key) => {
              if (key === "account") router.push("/settings/account");
              if (key === "logout") logoutForm.current?.requestSubmit();
            }}
          >
            <Dropdown.Item id="account" textValue={dict.nav.account}>
              <LuUser aria-hidden />
              <Label>{dict.nav.account}</Label>
            </Dropdown.Item>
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
