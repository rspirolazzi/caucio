import { NothingOpen } from "@/components/list-layout";
import { t } from "@/i18n";

/** The list is in the layout. */
export default function NoCustomer() {
  return <NothingOpen text={t("customers.choose")} />;
}
