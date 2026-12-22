"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { LuArrowLeft } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

const PAGES = ["sync", "members", "rates", "settings"] as const;

/**
 * On an administration page, the way back to the projects. Each page
 * carries its own heading.
 */
export function CatalogSubheader({ slug }: { slug: string }) {
  const { dict } = useI18n();
  const pathname = usePathname();
  const page = PAGES.find((p) => pathname === `/${slug}/${p}`);
  if (!page) return null;
  return (
    <Link
      href={`/${slug}`}
      className="-mb-2 flex w-fit items-center gap-1 text-sm text-muted hover:text-foreground"
    >
      <LuArrowLeft className="size-4" aria-hidden />
      {dict.project.back}
    </Link>
  );
}
