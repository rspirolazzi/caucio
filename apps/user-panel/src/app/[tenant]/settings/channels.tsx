import { useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import {
  CredentialsDialog, isBuyerChannel, RemoveDialog, TestDialog,
} from "@/components/channels/channel-dialogs";
import { Deliveries } from "@/components/channels/deliveries";
import { ErrorNotice, Notice } from "@/components/notice";
import { Screen } from "@/components/screen";
import { Text } from "@/components/text";
import { colors, radius } from "@/components/theme";
import { type MessageKey, t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { type Channel, type ChannelCode, senderChannel } from "@/lib/channels";

type Open = { what: "load" | "replace" | "test" | "remove"; channel: ChannelCode };

function describe({ is_configured, is_enabled, sender }: Channel): string {
  if (!is_configured) return t("channels.missing");
  const state = t(is_enabled ? "channels.active" : "channels.paused");
  return sender ? `${state} · ${t("channels.from", { sender })}` : state;
}

export default function Channels() {
  const tenant = useTenant();
  const { order } = useLocalSearchParams<{ order?: string }>();
  const { data, error, mutate } = useResource("/notification-channels", {});
  const [open, setOpen] = useState<Open | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [changing, setChanging] = useState<ChannelCode | null>(null);

  function start(next: Open) {
    setDone(null);
    setFailure(null);
    setOpen(next);
  }

  function finish(text: MessageKey, channel: ChannelCode) {
    setOpen(null);
    setDone(t(text, { channel: senderChannel(channel) }));
    void mutate();
  }

  async function enable(channel: ChannelCode, is_enabled: boolean) {
    setDone(null);
    setFailure(null);
    setChanging(channel);
    try {
      await request(tenant, "patch", "/notification-channels/{channel}", {
        path: { channel }, body: { is_enabled },
      });
      finish(is_enabled ? "channels.resumeDone" : "channels.pauseDone", channel);
      await mutate();
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setFailure(problem);
      void mutate();
    } finally {
      setChanging(null);
    }
  }

  const items = data?.items.filter(isBuyerChannel) ?? [];
  const isPaused = (code: ChannelCode) => items.some(({ channel, is_enabled }) => channel === code && !is_enabled);
  const shared = { onClose: () => setOpen(null), onRefresh: () => void mutate() };

  return (
    <Screen title={t("channels.title")}>
      {/* Whoever comes from an order wants to see its own first. */}
      {order && <Deliveries key={order} order={order} />}
      <Text>{t("channels.intro")}</Text>
      {error && <ErrorNotice title={t("channels.failed")} error={error} onRetry={() => void mutate()} />}
      {failure && <ErrorNotice title={t("channels.changeFailed")} error={failure} />}
      {done && <Notice tone="success" title={done} />}
      {!data && !error && <ActivityIndicator color={colors.primary} aria-label={t("common.loading")} />}
      {data && (
        <View role="list" aria-label={t("channels.title")} style={styles.list}>
          {items.map((item) => {
            const { channel, is_configured, is_enabled } = item;
            const button = (label: MessageKey, onPress: () => void) => (
              <Button
                variant="secondary"
                label={t(label)}
                accessibilityLabel={t("channels.actionOf", { action: t(label), channel: senderChannel(channel) })}
                needsConnection
                disabled={changing === channel}
                onPress={onPress}
              />
            );
            return (
              <View key={channel} role="listitem" style={styles.card}>
                <Text variant="strong">{senderChannel(channel)}</Text>
                <Text>{describe(item)}</Text>
                <View style={styles.actions}>
                  {!is_configured && button("channels.load", () => start({ what: "load", channel }))}
                  {is_configured && (
                    <>
                      {button("channels.test", () => start({ what: "test", channel }))}
                      {button(is_enabled ? "channels.pause" : "channels.resume", () => void enable(channel, !is_enabled))}
                      {button("channels.replace", () => start({ what: "replace", channel }))}
                      {button("channels.remove", () => start({ what: "remove", channel }))}
                    </>
                  )}
                </View>
              </View>
            );
          })}
        </View>
      )}
      {!order && <Deliveries />}
      {(open?.what === "load" || open?.what === "replace") && (
        <CredentialsDialog
          {...shared}
          channel={open.channel}
          replace={open.what === "replace"}
          onDone={() => finish("channels.saveDone", open.channel)}
        />
      )}
      {open?.what === "test" && (
        <TestDialog channel={open.channel} paused={isPaused(open.channel)} onClose={shared.onClose} />
      )}
      {open?.what === "remove" && (
        <RemoveDialog {...shared} channel={open.channel} onDone={() => finish("channels.removeDone", open.channel)} />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { gap: 12 },
  card: {
    padding: 14,
    gap: 4,
    borderWidth: 1,
    borderRadius: radius,
    borderColor: colors.neutral200,
    backgroundColor: colors.white,
  },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 8 },
});
