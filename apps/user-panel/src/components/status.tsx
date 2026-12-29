import { StyleSheet, View } from "react-native";
import { hasMessage, t } from "@/i18n";
import { Icon, type Sign } from "./icon";
import { Text } from "./text";
import { colors, tint } from "./theme";

const STATES: Record<string, { color: string; sign: Sign }> = {
  CREATED: { color: colors.created, sign: "dot" },
  IN_PREPARATION: { color: colors.preparation, sign: "progress" },
  READY: { color: colors.ready, sign: "box" },
  IN_TRANSIT: { color: colors.transit, sign: "arrow" },
  DELIVERED: { color: colors.delivered, sign: "check" },
  CANCELLED: { color: colors.cancelled, sign: "cross" },
  FAILED: { color: colors.failed, sign: "alert" },
};
/** The merchant adds states, and the brand has no color for them. */
const CUSTOM = { color: colors.neutral600, sign: "dot" } as const;

export function Chip({ color, sign, label }: { color: string; sign: Sign; label: string }) {
  return (
    <View style={[styles.chip, { backgroundColor: tint(color) }]}>
      <Icon sign={sign} color={color} size={14} />
      <Text style={styles.label}>{label}</Text>
    </View>
  );
}

/** The text is the one of the merchant, which can rename a state. */
export function OrderStatus({ code, label }: { code: string; label: string }) {
  const known = Object.hasOwn(STATES, code) && STATES[code];
  return <Chip {...(known || CUSTOM)} label={label} />;
}

export function channelName(channel: string): string {
  const key = `channel.${channel}`;
  return hasMessage(key) ? t(key) : channel;
}

/** Never with the colors of the platforms: see `brand/brand.md`. */
export function ChannelChip({ channel }: { channel: string }) {
  return (
    <View style={[styles.chip, { backgroundColor: colors.neutral100 }]}>
      <Text style={[styles.label, { color: colors.neutral600 }]}>
        {channelName(channel)}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  chip: {
    alignSelf: "flex-start",
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 2,
    borderRadius: 999,
  },
  label: { fontSize: 14, lineHeight: 20, flexShrink: 1 },
});
