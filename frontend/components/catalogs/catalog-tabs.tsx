"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { useI18n } from "@/i18n/provider";

/** The catalog's content tabs, on the pages they switch between. */
export function CatalogTabs({ slug }: { slug: string }) {
  const { dict } = useI18n();
  const pathname = usePathname();
  const t = dict.catalog.tabs;
  const tabs = [
    { href: `/${slug}`, label: t.projects },
    { href: `/${slug}/fonts`, label: t.fonts },
    { href: `/${slug}/icons`, label: t.icons },
    { href: `/${slug}/lab`, label: t.lab },
    { href: `/${slug}/printers`, label: t.printers },
    { href: `/${slug}/filaments`, label: t.filaments },
    { href: `/${slug}/supplies`, label: t.supplies },
  ];
  if (!tabs.some((tab) => tab.href === pathname)) return null;
  return (
    // The line is on the inside, for the tabs to sit on it: outside, they
    // stick out by a pixel and it can be scrolled up and down.
    <nav className="-mb-2 overflow-x-auto" aria-label={dict.catalog.sections}>
      <div className="flex w-full min-w-max gap-1 border-b border-separator">
        {tabs.map((tab) => {
          const active = tab.href === pathname;
          return (
            <Link
              key={tab.href}
              href={tab.href}
              aria-current={active ? "page" : undefined}
              className={`-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-medium ${
                active ? "border-accent text-foreground" : "border-transparent text-muted hover:text-foreground"
              }`}
            >
              {tab.label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
