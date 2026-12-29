import { useGlobalSearchParams } from "expo-router";
import { ListLayout } from "@/components/list-layout";
import { OrderList } from "@/components/orders/order-list";
import { useTitle } from "@/components/screen";
import { t } from "@/i18n";
import { readFilter } from "@/lib/orders";

export default function OrdersLayout() {
  const params = useGlobalSearchParams<{ id?: string }>();
  useTitle(params.id ? null : t("orders.title"));
  return (
    <ListLayout
      open={Boolean(params.id)}
      list={(visible) => <OrderList filter={readFilter(params)} openId={params.id} visible={visible} />}
    />
  );
}
