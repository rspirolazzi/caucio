import Link from "next/link";
import { t } from "@/i18n";

/** The one of Next.js has inline styles, which the security policy blocks. */
export default function NotFound() {
  return (
    <main className="page">
      <h1>{t("notFound.title")}</h1>
      <p>{t("notFound.text")}</p>
      <Link href="/">{t("notFound.home")}</Link>
    </main>
  );
}
