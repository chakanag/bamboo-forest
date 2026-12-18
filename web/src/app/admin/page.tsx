import type { Metadata } from "next";

import AdminClient from "@/components/admin/AdminClient";
import { APP_NAME } from "@/lib/site";

export const metadata: Metadata = {
  title: `관리자 · ${APP_NAME}`,
  robots: { index: false, follow: false },
};

export default function AdminPage() {
  return <AdminClient />;
}
