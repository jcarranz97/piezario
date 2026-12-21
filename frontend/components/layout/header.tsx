import Link from "next/link";

import type { Dictionary } from "@/i18n/dictionaries/en";

export function Header({ dict }: { dict: Dictionary }) {
  return (
    <header className="border-b border-neutral-200">
      <nav className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
        <Link href="/" className="text-lg font-semibold">
          {dict.app.name}
        </Link>
        <Link href="/login" className="text-sm text-neutral-600 hover:underline">
          {dict.nav.login}
        </Link>
      </nav>
    </header>
  );
}
