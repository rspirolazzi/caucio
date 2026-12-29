import { ActivityIndicator, Pressable, StyleSheet } from "react-native";
import { useConnection } from "@/lib/api/connection";
import { Text } from "./text";
import { colors, radius, TOUCH } from "./theme";

type ButtonProps = {
  /** The action, never "Aceptar". */
  label: string;
  onPress: () => void;
  variant?: "primary" | "secondary" | "danger";
  /** Waiting for the answer. */
  busy?: boolean;
  disabled?: boolean;
  /** It changes something in the server, so it waits for the connection. */
  needsConnection?: boolean;
  /** For a screen reader, when the label alone does not tell it from others. */
  accessibilityLabel?: string;
};

export function Button({
  label,
  onPress,
  variant = "primary",
  busy = false,
  disabled = false,
  needsConnection = false,
  accessibilityLabel,
}: ButtonProps) {
  const { offline } = useConnection();
  const blocked = busy || disabled || (needsConnection && offline);
  const color = variant === "secondary" ? colors.primary : colors.white;
  return (
    <Pressable
      role="button"
      aria-label={accessibilityLabel}
      aria-busy={busy}
      disabled={blocked}
      // The web would lose the focus of a button that is only waiting.
      tabIndex={0}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        styles[variant],
        pressed && styles.pressed,
        blocked && styles.blocked,
      ]}
    >
      {busy && <ActivityIndicator size="small" color={color} aria-hidden />}
      <Text variant="strong" style={{ color }}>
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: {
    minHeight: TOUCH,
    minWidth: TOUCH,
    paddingHorizontal: 16,
    paddingVertical: 8,
    borderRadius: radius,
    borderWidth: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
  },
  primary: { backgroundColor: colors.primary, borderColor: colors.primary },
  secondary: { backgroundColor: colors.white, borderColor: colors.primary },
  danger: { backgroundColor: colors.failed, borderColor: colors.failed },
  pressed: { opacity: 0.8 },
  blocked: { opacity: 0.55 },
});
