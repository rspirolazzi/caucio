import { useGlobalSearchParams } from "expo-router";
import { CustomerList } from "@/components/customers/customer-list";
import { ListLayout } from "@/components/list-layout";
import { useTitle } from "@/components/screen";
import { t } from "@/i18n";

export default function CustomersLayout() {
  const { id } = useGlobalSearchParams<{ id?: string }>();
  useTitle(id ? null : t("customers.title"));
  return <ListLayout open={Boolean(id)} list={() => <CustomerList openId={id} />} />;
}
