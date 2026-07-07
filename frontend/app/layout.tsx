import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Cortex AI — Multi-Agent Platform",
  description: "Coding with Cortex AI — your private real-time multi-agent dev team",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
