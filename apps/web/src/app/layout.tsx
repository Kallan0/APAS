import type { Metadata } from "next";
import "./globals.css";
import { ApasProvider } from "@/components/ApasContext";

export const metadata: Metadata = {
  title: "APAS — Agent Probation & Assurance Studio",
  description:
    "Brief, test, review, and govern AI colleagues before promotion into live HR operations.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-ivory text-ink selection:bg-terracotta/15 selection:text-ink">
        <ApasProvider>{children}</ApasProvider>
      </body>
    </html>
  );
}
