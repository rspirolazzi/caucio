import { useLocalSearchParams } from "expo-router";
import { useWindowDimensions } from "react-native";
import { OrderDetail } from "@/components/orders/order-detail";
import { readFilter } from "@/lib/orders";
import { WIDE } from "@/lib/routes";

export default function OrderScreen() {
  const params = useLocalSearchParams<{ id: string; customer?: string }>();
  const alone = useWindowDimensions().width < WIDE;
  return (
    <OrderDetail
      key={params.id}
      id={params.id}
      filter={readFilter(params)}
      alone={alone}
      customer={params.customer}
    />
  );
}
