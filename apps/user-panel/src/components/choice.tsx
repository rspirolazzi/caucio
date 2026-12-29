import { Pressable, StyleSheet, View } from "react-native";
import { Text } from "./text";
import { colors, TOUCH } from "./theme";

type ChoiceProps = {
  label: string;
  selected: boolean;
  onPress: () => void;
  /** One of several, and not one more. */
  single?: boolean;
  disabled?: boolean;
};

export function Choice({ label, selected, onPress, single = false, disabled = false }: ChoiceProps) {
  return (
    <Pressable
      role={single ? "radio" : "checkbox"}
      aria-checked={selected}
      disabled={disabled}
      // The web would lose the focus while it waits for the answer.
      tabIndex={0}
      onPress={onPress}
      style={[styles.choice, disabled && styles.disabled]}
    >
      <View style={[styles.box, single && styles.round, selected && styles.selected]} aria-hidden>
        {selected && <Text style={styles.sign}>{single ? "●" : "✓"}</Text>}
      </View>
      <Text style={styles.label}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  choice: { minHeight: TOUCH, flexDirection: "row", alignItems: "center", gap: 10 },
  disabled: { opacity: 0.55 },
  box: {
    width: 22,
    height: 22,
    alignItems: "center",
    justifyContent: "center",
    borderWidth: 1,
    borderRadius: 4,
    borderColor: colors.neutral600,
    backgroundColor: colors.white,
  },
  round: { borderRadius: 11 },
  selected: { backgroundColor: colors.primary, borderColor: colors.primary },
  sign: { color: colors.white, fontSize: 13, lineHeight: 18 },
  label: { flexShrink: 1 },
});
