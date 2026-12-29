import { useRouter } from "expo-router";
import { createContext, type ReactNode, useContext, useEffect, useRef, useState } from "react";
import { StyleSheet, View } from "react-native";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import type { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import {
  applyRead, type Notice as Item, noticeHelp, noticeHref, type NoticePage, type NoticesRead, noticeTitle,
} from "@/lib/notices";
import { destinationOf } from "@/lib/routes";
import { playNotice } from "@/lib/sound";
import { Button } from "./button";
import { Notice } from "./notice";
import { Text } from "./text";
import { colors, radius } from "./theme";

const VISIBLE_MS = 10_000;

type Notices = {
  page: NoticePage | undefined;
  error: ApiError | undefined;
  retry: () => void;
  /** Rejects with an `ApiError`. */
  markRead: (which: NoticesRead) => Promise<void>;
  /** The ones that arrived just now and are over the screen. */
  arrived: Item[];
  dismiss: () => void;
};

const NoticesContext = createContext<Notices | null>(null);

export function useNotices(): Notices {
  const notices = useContext(NoticesContext);
  if (!notices) throw new Error("There is no NoticesProvider");
  return notices;
}

type NoticesProviderProps = {
  /** Who can only read has no notices. */
  enabled: boolean;
  children: ReactNode;
};

/** Asks for the notices once for every place that shows them, and tells when there are new ones. */
export function NoticesProvider({ enabled, children }: NoticesProviderProps) {
  const tenant = useTenant();
  const { data: page, error, mutate } = useResource(
    "/notices", enabled ? { query: { limit: 50 } } : null, { live: true, whenHidden: true },
  );
  const { data: preferences } = useResource("/me/preferences", enabled ? {} : null);
  const [arrivedIds, setArrivedIds] = useState<string[]>([]);
  const known = useRef<Set<string> | null>(null);
  const sound = useRef(false);

  useEffect(() => {
    sound.current = preferences?.sound_enabled ?? false;
  });

  useEffect(() => {
    if (!page) return;
    const before = known.current;
    known.current = new Set([...(before ?? []), ...page.items.map(({ id }) => id)]);
    // What was waiting when the application opened is only in the counter.
    if (!before) return;
    const fresh = page.items.filter(({ id, read }) => !read && !before.has(id)).map(({ id }) => id);
    if (!fresh.length) return;
    setArrivedIds((shown) => [...fresh, ...shown]);
    if (sound.current) void playNotice();
  }, [page]);

  useEffect(() => {
    if (!arrivedIds.length) return;
    // Each new one starts the time again.
    const timer = setTimeout(() => setArrivedIds([]), VISIBLE_MS);
    return () => clearTimeout(timer);
  }, [arrivedIds]);

  async function markRead(which: NoticesRead) {
    const { unread } = await request(tenant, "post", "/notices/read", { body: which });
    await mutate((now) => now && { ...now, items: applyRead(now.items, which), unread }, {
      revalidate: false,
    });
  }

  const value: Notices = {
    page: enabled ? page : undefined,
    error,
    retry: () => void mutate(),
    markRead,
    arrived: (page?.items ?? []).filter(({ id, read }) => !read && arrivedIds.includes(id)),
    dismiss: () => setArrivedIds([]),
  };
  return <NoticesContext value={value}>{children}</NoticesContext>;
}

/** For the name of the section. */
export function useNoticesLabel(): string {
  const unread = useNotices().page?.unread ?? 0;
  if (!unread) return t("notices.title");
  return t("notices.titleCount", { count: unread > 99 ? "99+" : unread });
}

/** Over any screen. Several are only one, so that a busy hour does not cover it. */
export function ArrivedNotices() {
  const tenant = useTenant();
  const router = useRouter();
  const { arrived, dismiss, markRead } = useNotices();
  const [only] = arrived;

  function open() {
    dismiss();
    const href = arrived.length === 1 && only ? noticeHref(tenant, only) : null;
    if (!href || !only) return router.push(destinationOf(tenant, `/${tenant}/notices`));
    // The order is what matters. If this fails, the notice stays unread.
    markRead({ ids: [only.id] }).catch(() => {});
    router.push(href);
  }

  const single = arrived.length === 1 && only;
  return (
    // Always there: a screen reader only tells what changes inside of something it knows.
    <View role="status" aria-live="polite" style={styles.over} pointerEvents="box-none">
      {only && (
        <View style={styles.card}>
          <Notice
            quiet
            tone={arrived.some(({ type }) => type !== "order.created") ? "warning" : "info"}
            title={single ? noticeTitle(single) : t("notices.arrived", { count: arrived.length })}
          >
            {single && noticeHelp(single) && <Text>{noticeHelp(single)}</Text>}
            <View style={styles.actions}>
              <Button
                label={t(single && single.order_id ? "notices.openOrder" : "notices.openAll")}
                onPress={open}
              />
              <Button variant="secondary" label={t("notices.close")} onPress={dismiss} />
            </View>
          </Notice>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  over: { position: "absolute", left: 12, right: 12, bottom: 12, alignItems: "flex-end" },
  // The color of a notice is almost transparent, and here there is a screen behind.
  card: {
    width: "100%",
    maxWidth: 420,
    borderRadius: radius,
    backgroundColor: colors.white,
    boxShadow: "0 4px 16px rgba(10, 31, 51, 0.25)",
  },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 6 },
});
