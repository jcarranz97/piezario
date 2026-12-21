import Link from "next/link";

import { getServerI18n } from "@/i18n/server";
import { getCurrentUser } from "@/lib/session";

import { CatalogCrumb } from "./catalog-crumb";
import { UserMenu } from "./user-menu";

export async function Header() {
  const [{ dict }, user] = await Promise.all([getServerI18n(), getCurrentUser()]);
  return (
    <header className="border-b border-separator bg-surface">
      <nav className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-3">
        <div className="flex min-w-0 items-center gap-2">
          <Link href="/" className="text-lg font-semibold tracking-tight">
            {dict.app.name}
          </Link>
          {user && <CatalogCrumb />}
        </div>
        {user && (
          <UserMenu
            username={user.username}
            displayName={user.display_name}
            isAdmin={user.role === "admin"}
          />
        )}
      </nav>
    </header>
  );
}
