import { useId } from "react";
import { StyleSheet, TextInput, type TextInputProps, View } from "react-native";
import { Icon } from "./icon";
import { Text } from "./text";
import { colors, fonts, radius, TOUCH } from "./theme";

type FieldProps = Omit<TextInputProps, "style"> & { label: string; hint?: string; error?: string };

export function Field({ label, hint, error, ...input }: FieldProps) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ");
  // Only the web has these. A phone reads the error when it appears.
  const web = {
    "aria-describedby": described || undefined,
    "aria-invalid": error ? true : undefined,
  } as object;
  return (
    <View style={styles.field}>
      <Text variant="strong" nativeID={`${id}-label`}>
        {label}
      </Text>
      <TextInput
        placeholderTextColor={colors.neutral600}
        {...input}
        {...web}
        aria-labelledby={`${id}-label`}
        style={[styles.input, Boolean(error) && styles.invalid]}
      />
      {hint && (
        <Text variant="small" nativeID={`${id}-hint`}>
          {hint}
        </Text>
      )}
      {error && (
        <View style={styles.error} nativeID={`${id}-error`} aria-live="polite">
          <Icon sign="alert" color={colors.failed} />
          <Text style={{ color: colors.failed, flexShrink: 1 }}>{error}</Text>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  field: { gap: 4 },
  input: {
    minHeight: TOUCH,
    paddingHorizontal: 12,
    borderWidth: 1,
    borderRadius: radius,
    borderColor: colors.neutral600,
    backgroundColor: colors.white,
    color: colors.neutral900,
    fontFamily: fonts.body,
    fontSize: 16,
  },
  invalid: { borderColor: colors.failed, borderWidth: 2 },
  error: { flexDirection: "row", gap: 6 },
});
