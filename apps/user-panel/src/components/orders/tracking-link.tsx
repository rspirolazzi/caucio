import { Link } from "expo-router";
import { useRef, useState } from "react";
import { Platform, Share, StyleSheet, View } from "react-native";
import { canSee } from "@/components/access/sections";
import { Button } from "@/components/button";
import { CopyText } from "@/components/copy-text";
import { DecisionDialog } from "@/components/decision-dialog";
import { ErrorNotice, Notice } from "@/components/notice";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import type { components } from "@/lib/api/schema";
import { formatDate } from "@/lib/format";
import { useMe } from "@/lib/me";
import { deliveriesHref } from "@/lib/routes";

type Order = { id: string; reference: string };

/** Some browsers have nothing to share with, and then it is only copied. */
const canShare = () => Platform.OS !== "web" || typeof navigator.share === "function";

/** It opens the order without a password, so it is only asked for when somebody wants it. */
export function TrackingLink({ order }: { order: Order }) {
  const tenant = useTenant();
  const me = useMe();
  const [link, setLink] = useState<components["schemas"]["TrackingLink"] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [asking, setAsking] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [revoked, setRevoked] = useState(false);
  const busy = useRef(false);

  async function ask() {
    if (busy.current) return;
    busy.current = true;
    setAsking(true);
    setError(null);
    setRevoked(false);
    try {
      setLink(await request(tenant, "post", "/orders/{order_id}/tracking-link", { path: { order_id: order.id } }));
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setError(problem);
    } finally {
      busy.current = false;
      setAsking(false);
    }
  }

  async function share(url: string) {
    const message = t("tracking.message", { merchant: me.merchant_name, reference: order.reference });
    try {
      // Android only sends the message.
      await Share.share(Platform.OS === "web" ? { message, url } : { message: `${message} ${url}` });
    } catch {
      // Closed without choosing anybody. The link can still be copied.
    }
  }

  return (
    <>
      <Text>{t("tracking.text")}</Text>
      {error && <ErrorNotice title={t("tracking.failed")} error={error} />}
      {revoked && <Notice tone="success" title={t("tracking.revoked")} />}
      {!link && (
        <View style={styles.actions}>
          <Button variant="secondary" label={t("tracking.get")} busy={asking} needsConnection onPress={() => void ask()} />
        </View>
      )}
      {link && (
        <>
          <CopyText label={t("tracking.label")} value={link.url} />
          {link.expires_at && (
            <Text variant="small">
              {t("tracking.expires", { date: formatDate(link.expires_at, { full: true }) })}
            </Text>
          )}
          <View style={styles.actions}>
            {canShare() && <Button label={t("tracking.share")} onPress={() => void share(link.url)} />}
            <Button variant="secondary" label={t("tracking.revoke")} needsConnection onPress={() => setRevoking(true)} />
          </View>
        </>
      )}
      {canSee(me, "admin") && (
        <Link href={deliveriesHref(tenant, order.id)} style={styles.link}>
          <Text variant="strong" style={{ color: colors.primary }}>
            {t("tracking.deliveries")}
          </Text>
        </Link>
      )}
      {revoking && (
        <DecisionDialog
          danger
          title={t("tracking.revokeTitle", { reference: order.reference })}
          action={t("tracking.revoke")}
          failure={t("tracking.revokeFailed")}
          uncertain={t("tracking.uncertain")}
          onSubmit={() =>
            request(tenant, "delete", "/orders/{order_id}/tracking-link", {
              path: { order_id: order.id },
            }).then(() => {
              setLink(null);
              setRevoking(false);
              setRevoked(true);
            })
          }
          onClose={() => setRevoking(false)}
          onRefresh={() => {}}
        >
          <Text>{t("tracking.revokeText")}</Text>
        </DecisionDialog>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 12 },
  link: { alignSelf: "flex-start", paddingVertical: 10 },
});
