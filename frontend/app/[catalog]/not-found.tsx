import Link from "next/link";

import { getServerI18n } from "@/i18n/server";

export default async function CatalogNotFound() {
  const { dict } = await getServerI18n();
  return (
    <div className="py-16 text-center">
      <p className="text-lg font-medium">404</p>
      <Link href="/catalogs" className="text-sm text-muted underline">
        {dict.nav.catalogs}
      </Link>
    </div>
  );
}
