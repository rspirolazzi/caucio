import { setStringAsync } from "expo-clipboard";
import { useState } from "react";
import { StyleSheet, View } from "react-native";
import { t } from "@/i18n";
import { Button } from "./button";
import { Text } from "./text";
import { colors, radius } from "./theme";

type CopyTextProps = {
  /** What is copied, to tell this button from others. */
  label: string;
  value: string;
};

export function CopyText({ label, value }: CopyTextProps) {
  const [result, setResult] = useState<"copied" | "failed" | null>(null);

  async function copy() {
    try {
      setResult((await setStringAsync(value)) ? "copied" : "failed");
    } catch {
      // Without permission, or without https. The text can still be selected.
      setResult("failed");
    }
  }

  return (
    <View style={styles.block}>
      <View style={styles.value}>
        <Text variant="mono" selectable>
          {value}
        </Text>
      </View>
      <Button
        variant="secondary"
        label={t("copy.button")}
        accessibilityLabel={t("copy.action", { label })}
        onPress={copy}
      />
      <Text variant="small" role="status" aria-live="polite">
        {result ? t(`copy.${result}`) : ""}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  block: { gap: 8 },
  value: { padding: 12, borderRadius: radius, backgroundColor: colors.neutral100 },
});
