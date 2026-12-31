import { useEffect, useState } from "react";
import { StyleSheet, View } from "react-native";
import { Icon } from "@/components/icon";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { formatLeft, isUrgent, timeLeft } from "@/lib/channel-actions";
import type { OrderSummary } from "@/lib/orders";

/** What is left to answer the order. A screen reader is not told each second. */
export function ResponseTimer({ order }: { order: OrderSummary }) {
  const [now, setNow] = useState(Date.now);
  const left = timeLeft(order, now);
  const running = left !== null && left > 0;

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);

  if (left === null) return null;
  const urgent = isUrgent(order, left);
  const text = !running ? "timer.over" : urgent ? "timer.urgent" : "timer.left";
  return (
    <View role="timer" style={styles.timer}>
      {urgent && <Icon sign="alert" color={colors.failed} size={16} />}
      <Text variant="strong" style={urgent && { color: colors.failed }}>
        {t(text, { time: formatLeft(left) })}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  timer: { flexDirection: "row", alignItems: "center", gap: 6 },
});
