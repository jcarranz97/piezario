"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { useI18n } from "@/i18n/provider";

/** Projects · Fonts · Icons, on the three pages they switch between. */
export function CatalogTabs({ slug }: { slug: string }) {
  const { dict } = useI18n();
  const pathname = usePathname();
  const t = dict.catalog.tabs;
  const tabs = [
    { href: `/${slug}`, label: t.projects },
    { href: `/${slug}/fonts`, label: t.fonts },
    { href: `/${slug}/icons`, label: t.icons },
  ];
  if (!tabs.some((tab) => tab.href === pathname)) return null;
  return (
    <nav className="-mb-2 flex gap-1 border-b border-separator" aria-label={dict.catalog.sections}>
      {tabs.map((tab) => {
        const active = tab.href === pathname;
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={active ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${
              active ? "border-accent text-foreground" : "border-transparent text-muted hover:text-foreground"
            }`}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
