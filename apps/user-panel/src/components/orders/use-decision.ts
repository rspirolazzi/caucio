import { useRef } from "react";
import { useSWRConfig } from "swr";
import { request } from "@/lib/api/client";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import type { ChannelDecision } from "@/lib/channel-actions";
import { newKey } from "@/lib/new-key";
import type { OrderDetail } from "@/lib/orders";

/** Shows the answer of the API in every place that has the order. */
export function useShowOrder(id: string) {
  const { mutate } = useSWRConfig();
  return async (changed: OrderDetail) => {
    await mutate(JSON.stringify(["/orders/{order_id}", { path: { order_id: id } }]), changed, {
      revalidate: false,
    });
    void mutate((key) => typeof key === "string" && key.startsWith('["/orders",'));
  };
}

/** What can be decided about an order, and how to send it. */
export function useDecision(id: string) {
  const tenant = useTenant();
  const show = useShowOrder(id);
  const { data: order, error, mutate } = useResource("/orders/{order_id}", { path: { order_id: id } });
  // The same decision again keeps its key: the first one may have arrived.
  const sent = useRef<{ decision: string; key: string } | null>(null);

  async function decide(decision: Omit<ChannelDecision, "idempotency_key">) {
    const text = JSON.stringify(decision);
    if (sent.current?.decision !== text) sent.current = { decision: text, key: newKey() };
    await show(
      await request(tenant, "post", "/orders/{order_id}/channel-actions", {
        path: { order_id: id },
        body: { ...decision, idempotency_key: sent.current.key },
      }),
    );
  }

  return { order, error, refresh: () => void mutate(), decide };
}
