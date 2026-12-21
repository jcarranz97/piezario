import type { Metadata } from "next";

import { Header } from "@/components/layout/header";
import { getServerI18n } from "@/i18n/server";

import "./globals.css";

export const metadata: Metadata = {
  title: "Piezario",
};

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const { locale, dict } = await getServerI18n();
  return (
    <html lang={locale}>
      <body className="min-h-screen bg-neutral-50 text-neutral-900 antialiased">
        <Header dict={dict} />
        <main className="mx-auto max-w-5xl px-6 py-10">{children}</main>
      </body>
    </html>
  );
}
