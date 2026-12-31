import { Link } from "expo-router";
import { useRef, useState } from "react";
import { Pressable, StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import { Icon } from "@/components/icon";
import { ErrorNotice } from "@/components/notice";
import { useNotices } from "@/components/notices";
import { ResourceList } from "@/components/resource-list";
import { useTitle } from "@/components/screen";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { isUnreachable } from "@/lib/api/connection";
import { useTenant } from "@/lib/api/provider";
import { formatDate } from "@/lib/format";
import {
  applyRead, mergeNotices, type Notice, noticeHelp, noticeHref, type NoticePage, type NoticesRead, noticeTitle,
} from "@/lib/notices";

const SIGNS = {
  "order.created": { sign: "dot", color: colors.created },
  "order.cancelled": { sign: "cross", color: colors.failed },
  "order.expiring": { sign: "alert", color: colors.preparation },
  "order.modified": { sign: "alert", color: colors.preparation },
  "channel.action_failed": { sign: "alert", color: colors.failed },
  "channel.credentials_rejected": { sign: "alert", color: colors.failed },
  "ingestion.failed": { sign: "alert", color: colors.failed },
} as const;

function NoticeRow({ notice, onRead }: { notice: Notice; onRead: () => void }) {
  const href = noticeHref(useTenant(), notice);
  const help = noticeHelp(notice);
  const content = (
    <>
      <View style={styles.sign}>
        <Icon {...SIGNS[notice.type]} size={18} />
      </View>
      <View style={styles.text}>
        <Text variant={notice.read ? "body" : "strong"}>{noticeTitle(notice)}</Text>
        {help && <Text>{help}</Text>}
        <Text variant="small">
          {formatDate(notice.occurred_at)}
          {!notice.read && ` · ${t("notices.unread")}`}
        </Text>
        {!href && !notice.read && (
          <View style={styles.action}>
            <Button variant="secondary" needsConnection label={t("notices.markOne")} onPress={onRead} />
          </View>
        )}
      </View>
    </>
  );
  const style = notice.read ? styles.row : styles.unreadRow;
  if (!href) return <View style={style}>{content}</View>;
  return (
    <Link href={href} onPress={notice.read ? undefined : onRead} asChild>
      <Pressable style={style}>{content}</Pressable>
    </Link>
  );
}

export default function Notices() {
  const tenant = useTenant();
  const { page, error, retry, markRead } = useNotices();
  const [seen, setSeen] = useState<NoticePage>();
  const [items, setItems] = useState<Notice[]>();
  /** Where the oldest page ended. Undefined while there is only the first one. */
  const [end, setEnd] = useState<string | null>();
  const [failure, setFailure] = useState<{ title: string; error: ApiError; retry: () => void } | null>(null);
  const [marking, setMarking] = useState(false);
  const loading = useRef(false);
  useTitle(t("notices.title"));

  if (page && page !== seen) {
    setSeen(page);
    const merged = mergeNotices(items ?? [], page);
    setItems(merged.items);
    if (!merged.joined) setEnd(undefined);
  }

  async function loadMore() {
    const cursor = end === undefined ? page?.next_cursor : end;
    if (!cursor || loading.current) return;
    loading.current = true;
    setFailure(null);
    try {
      const older = await request(tenant, "get", "/notices", { query: { limit: 50, cursor } });
      setItems((loaded = []) => {
        const known = new Set(loaded.map(({ id }) => id));
        return [...loaded, ...older.items.filter(({ id }) => !known.has(id))];
      });
      setEnd(older.next_cursor);
    } catch (problem) {
      setFailure({ title: t("notices.failed"), error: problem as ApiError, retry: () => void loadMore() });
    } finally {
      loading.current = false;
    }
  }

  async function mark(which: NoticesRead) {
    setFailure(null);
    setMarking(true);
    try {
      await markRead(which);
      setItems((loaded = []) => applyRead(loaded, which));
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setFailure({ title: t("notices.markFailed"), error: problem, retry: () => void mark(which) });
    } finally {
      setMarking(false);
    }
  }

  const newest = items?.[0];
  return (
    <View role="main" style={styles.page}>
      <View style={styles.header}>
        <Text variant="title">{t("notices.title")}</Text>
        {failure && <ErrorNotice title={failure.title} error={failure.error} onRetry={failure.retry} />}
        {newest && (page?.unread ?? 0) > 0 && (
          <View style={styles.action}>
            <Button
              variant="secondary"
              label={t("notices.markAll")}
              busy={marking}
              needsConnection
              // Not simply all of them: one can arrive before this does.
              onPress={() => void mark({ up_to: newest.id })}
            />
          </View>
        )}
      </View>
      <ResourceList
        label={t("notices.title")}
        items={items}
        error={error}
        renderItem={(notice) => (
          <NoticeRow notice={notice} onRead={() => void mark({ ids: [notice.id] })} />
        )}
        empty={t("notices.none")}
        failure={t("notices.failed")}
        onRetry={retry}
        onMore={() => void loadMore()}
        footer={
          error && !isUnreachable(error) ? (
            <ErrorNotice title={t("notices.failed")} error={error} onRetry={retry} />
          ) : undefined
        }
      />
    </View>
  );
}

const row = {
  flexDirection: "row",
  gap: 12,
  padding: 14,
  borderBottomWidth: 1,
  borderBottomColor: colors.neutral200,
  borderLeftWidth: 4,
  borderLeftColor: colors.white,
  backgroundColor: colors.white,
} as const;
const styles = StyleSheet.create({
  page: { flex: 1, width: "100%", maxWidth: 720 },
  header: { padding: 16, gap: 12 },
  row,
  unreadRow: { ...row, borderLeftColor: colors.primary },
  // Each sign has its own width, and the texts have to start at the same place.
  sign: { width: 18, alignItems: "center" },
  text: { flex: 1, gap: 4 },
  action: { flexDirection: "row" },
});
