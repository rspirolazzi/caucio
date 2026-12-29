import type { ReactNode } from "react";
import { StyleSheet, View } from "react-native";
import { t } from "@/i18n";
import { type ApiError, errorText } from "@/lib/api/errors";
import { Button } from "./button";
import { Icon, type Sign } from "./icon";
import { Text } from "./text";
import { colors, radius, tint } from "./theme";

const TONES = {
  info: { color: colors.primary, sign: "dot" },
  success: { color: colors.delivered, sign: "check" },
  warning: { color: colors.preparation, sign: "alert" },
  danger: { color: colors.failed, sign: "alert" },
} as const satisfies Record<string, { color: string; sign: Sign }>;

type NoticeProps = {
  tone: keyof typeof TONES;
  title: string;
  children?: ReactNode;
  /** Inside something that a screen reader already says. */
  quiet?: boolean;
};

/** A screen reader says it when it appears. */
export function Notice({ tone, title, children, quiet = false }: NoticeProps) {
  const { color, sign } = TONES[tone];
  const urgent = tone === "danger";
  return (
    <View
      role={quiet ? undefined : urgent ? "alert" : "status"}
      aria-live={quiet ? undefined : urgent ? "assertive" : "polite"}
      style={[styles.notice, { borderLeftColor: color, backgroundColor: tint(color) }]}
    >
      <Icon sign={sign} color={color} size={18} />
      <View style={styles.body}>
        <Text variant="strong">{title}</Text>
        {children}
      </View>
    </View>
  );
}

type ErrorNoticeProps = {
  /** What could not be done or shown. */
  title: string;
  error: ApiError;
  onRetry?: () => void;
  /** Trying again. */
  busy?: boolean;
};

export function ErrorNotice({ title, error, onRetry, busy }: ErrorNoticeProps) {
  return (
    <Notice tone="danger" title={title}>
      <Text>{errorText(error)}</Text>
      {error.reference && (
        <Text variant="small">
          {t("error.reference")}{" "}
          <Text variant="mono" selectable>
            {error.reference}
          </Text>
        </Text>
      )}
      {onRetry && (
        <View style={styles.action}>
          <Button variant="secondary" label={t("common.retry")} busy={busy} onPress={onRetry} />
        </View>
      )}
    </Notice>
  );
}

const styles = StyleSheet.create({
  notice: {
    flexDirection: "row",
    gap: 10,
    padding: 12,
    borderLeftWidth: 4,
    borderRadius: radius,
  },
  body: { flex: 1, gap: 4 },
  action: { flexDirection: "row", marginTop: 4 },
});
