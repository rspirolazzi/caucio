import type { Metadata } from "next";
import { Operators } from "@/components/operators/operators";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("operators.title") };

export default function OperatorsPage() {
  return <Operators />;
}
