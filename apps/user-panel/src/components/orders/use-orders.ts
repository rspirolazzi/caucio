import { useRef, useState } from "react";
import { request } from "@/lib/api/client";
import type { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { isSending } from "@/lib/channel-actions";
import { mergeOrders, type OrderPage, type OrderQuery, type OrderSummary } from "@/lib/orders";
import { searchHeader } from "@/lib/use-search";

const PAGE = 50;
/** As many as the API gives at once. What is older is not refreshed until it is opened. */
const REFRESHED = 200;

/** The orders of one filter. Another filter needs another component, with its own `key`. */
export function useOrders(query: OrderQuery, search: string, live: boolean) {
  const tenant = useTenant();
  const [limit, setLimit] = useState(PAGE);
  const { data, error, mutate } = useResource("/orders", { ...searchHeader(search), query: { ...query, limit } }, {
    live,
    hurry: (page) => page.items.some(isSending),
  });
  const [items, setItems] = useState<OrderSummary[]>();
  const [page, setPage] = useState<OrderPage>();
  /** Where the oldest page ended. Undefined while there is only the one that is refreshed. */
  const [end, setEnd] = useState<string | null>();
  const [olderError, setOlderError] = useState<ApiError>();
  const loading = useRef(false);

  // With a longer page on its way there is no data, and the previous orders stay.
  if (data && data !== page) {
    setPage(data);
    setItems(end === undefined ? data.items : mergeOrders(items ?? [], data));
  }

  async function loadMore() {
    const cursor = end === undefined ? data?.next_cursor : end;
    if (!cursor || loading.current) return;
    if (limit < REFRESHED) {
      setLimit(limit + PAGE);
      return;
    }
    loading.current = true;
    setOlderError(undefined);
    try {
      const older = await request(tenant, "get", "/orders", {
        ...searchHeader(search),
        query: { ...query, limit: PAGE, cursor },
      });
      setItems((loaded = []) => {
        const known = new Set(loaded.map(({ id }) => id));
        return [...loaded, ...older.items.filter(({ id }) => !known.has(id))];
      });
      setEnd(older.next_cursor);
    } catch (failure) {
      setOlderError(failure as ApiError);
    } finally {
      loading.current = false;
    }
  }

  return { items, error: error ?? olderError, loadMore, retry: () => (olderError ? loadMore() : mutate()) };
}
