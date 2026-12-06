import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "MCS Simulation Lab",
  description: "Multiplayer mechanical circulatory support simulation (synthetic patients only)",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
