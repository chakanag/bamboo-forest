import type { Metadata, Viewport } from "next";

import PageZoom from "@/components/PageZoom";
import ServiceWorker from "@/components/ServiceWorker";
import { APP_NAME, APP_TAGLINE } from "@/lib/site";
import "./globals.css";

export const metadata: Metadata = {
  title: APP_NAME,
  description: APP_TAGLINE,
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000"),
  openGraph: { title: APP_NAME, description: APP_TAGLINE, type: "website", siteName: APP_NAME },
  twitter: { card: "summary_large_image" },
  appleWebApp: { capable: true, title: APP_NAME, statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = {
  themeColor: "#05060f",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>
        {children}
        <PageZoom />
        <ServiceWorker />
      </body>
    </html>
  );
}
