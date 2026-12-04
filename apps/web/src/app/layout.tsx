import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { RegisterServiceWorker } from "./register-service-worker";

export const metadata: Metadata = {
  title: "SynapseX",
  appleWebApp: { capable: true, title: "SynapseX" },
  icons: {
    icon: [
      { url: "/synapsex-favicon-light.png", sizes: "32x32", type: "image/png" },
      { url: "/synapsex-favicon-dark.png", sizes: "32x32", type: "image/png", media: "(prefers-color-scheme: dark)" },
    ],
    apple: "/synapsex-192.png",
  },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ru">
      <body>{children}<RegisterServiceWorker /></body>
    </html>
  );
}
