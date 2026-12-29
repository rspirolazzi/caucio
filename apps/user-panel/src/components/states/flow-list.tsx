import type { ReactNode } from "react";
import { StyleSheet, View } from "react-native";
import { OrderStatus } from "@/components/status";
import { Text } from "@/components/text";
import { colors, radius } from "@/components/theme";
import { t } from "@/i18n";
import { type FlowState, type StateFlow, stepsOf } from "@/lib/states";

type FlowListProps = {
  flow: StateFlow;
  label: string;
  /** The states that the change puts in. */
  added?: FlowState[];
  action?: (state: FlowState) => ReactNode;
};

export function FlowList({ flow, label, added = [], action }: FlowListProps) {
  return (
    <View role="list" aria-label={label} style={styles.list}>
      {stepsOf(flow).map((state, index) => {
        const isNew = added.some(({ code }) => code === state.code);
        return (
          <View key={state.code} role="listitem" style={[styles.step, isNew && styles.added]}>
            <Text style={styles.number}>{index + 1}</Text>
            <View style={styles.names}>
              <OrderStatus code={state.code} label={state.label} />
              {isNew && <Text variant="strong">{t("states.new")}</Text>}
              {state.replaces && (
                <Text variant="small">{t("states.insteadOf", { state: state.replaces })}</Text>
              )}
            </View>
            {action?.(state)}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  list: { gap: 8 },
  step: {
    minHeight: 60,
    paddingHorizontal: 14,
    paddingVertical: 8,
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    borderWidth: 1,
    borderRadius: radius,
    borderColor: colors.neutral200,
    backgroundColor: colors.white,
  },
  added: { borderColor: colors.primary, borderWidth: 2 },
  number: { minWidth: 18, color: colors.neutral600 },
  names: { flexGrow: 1, flexShrink: 1, gap: 4 },
});
