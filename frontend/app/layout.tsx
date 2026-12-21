import type { Metadata } from "next";

import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { I18nProvider } from "@/i18n/provider";
import { getServerI18n } from "@/i18n/server";

import "./globals.css";

export const metadata: Metadata = {
  title: "Piezario",
};

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const { locale, dict, timeZone } = await getServerI18n();
  return (
    <html lang={locale}>
      <body className="min-h-screen bg-background text-foreground antialiased">
        <I18nProvider locale={locale} dict={dict} timeZone={timeZone}>
          <Header />
          <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
          <Footer />
        </I18nProvider>
      </body>
    </html>
  );
}
