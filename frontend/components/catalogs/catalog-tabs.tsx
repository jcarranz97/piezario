"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { useI18n } from "@/i18n/provider";

export function CatalogTabs({ slug, synced }: { slug: string; synced: boolean }) {
  const { dict } = useI18n();
  const pathname = usePathname();
  const base = `/${slug}`;
  const tabs = [
    { href: base, label: dict.catalog.tabs.projects },
    ...(synced ? [{ href: `${base}/sync`, label: dict.catalog.tabs.sync }] : []),
    { href: `${base}/members`, label: dict.catalog.tabs.members },
    { href: `${base}/settings`, label: dict.catalog.tabs.settings },
  ];
  return (
    <nav className="flex gap-1 border-b border-separator">
      {tabs.map((tab) => {
        // Project pages live under the Projects tab.
        const active =
          pathname === tab.href ||
          (tab.href === base && pathname.startsWith(`${base}/projects/`));
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={active ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${
              active
                ? "border-accent font-medium text-foreground"
                : "border-transparent text-muted hover:text-foreground"
            }`}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
