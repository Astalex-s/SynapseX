import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { RegisterServiceWorker } from "./register-service-worker";

export const metadata: Metadata = {
  title: "SynapseX",
  appleWebApp: { capable: true, title: "SynapseX" },
  icons: { apple: "/synapsex-192.png" },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ru">
      <body>{children}<RegisterServiceWorker /></body>
    </html>
  );
}
