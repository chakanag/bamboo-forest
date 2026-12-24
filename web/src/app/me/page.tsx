import type { Metadata } from "next";

import MeClient from "@/components/account/MeClient";
import SiteFooter from "@/components/SiteFooter";
import { APP_NAME } from "@/lib/site";

export const metadata: Metadata = {
  title: `내 별 · ${APP_NAME}`,
  robots: { index: false },
};

export default function MePage() {
  return (
    <>
      <MeClient />
      <div className="me-footer">
        <SiteFooter />
      </div>
    </>
  );
}
