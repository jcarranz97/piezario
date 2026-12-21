import Link from "next/link";

import { getServerI18n } from "@/i18n/server";
import { getCurrentUser } from "@/lib/session";

import { UserMenu } from "./user-menu";

export async function Header() {
  const [{ dict }, user] = await Promise.all([getServerI18n(), getCurrentUser()]);
  return (
    <header className="border-b border-separator bg-surface">
      <nav className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-3">
        <div className="flex items-center gap-6">
          <Link href="/" className="text-lg font-semibold tracking-tight">
            {dict.app.name}
          </Link>
          {user && (
            <Link href="/" className="text-sm text-muted hover:text-foreground">
              {dict.nav.catalogs}
            </Link>
          )}
          {user?.role === "admin" && (
            <Link
              href="/admin/users"
              className="text-sm text-muted hover:text-foreground"
            >
              {dict.nav.users}
            </Link>
          )}
        </div>
        {user && (
          <UserMenu
            username={user.username}
            displayName={user.display_name}
          />
        )}
      </nav>
    </header>
  );
}
