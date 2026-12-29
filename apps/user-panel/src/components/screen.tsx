import { type ReactNode, useEffect } from "react";
import { Platform, ScrollView, StyleSheet } from "react-native";
import { t } from "@/i18n";
import { Text } from "./text";

type ScreenProps = {
  title: string;
  children: ReactNode;
  /** In the middle, for what is shown before entering. */
  centered?: boolean;
};

/** The title of the tab. Null leaves it to another component. */
export function useTitle(title: string | null) {
  useEffect(() => {
    if (Platform.OS === "web" && title) document.title = `${title} · ${t("app.name")}`;
  }, [title]);
}

/** The frame of a screen. A narrow column is easier to read, also in a wide window. */
export function Screen({ title, children, centered = false }: ScreenProps) {
  useTitle(title);
  return (
    <ScrollView
      role="main"
      style={styles.scroll}
      contentContainerStyle={[styles.content, centered && styles.centered]}
      keyboardShouldPersistTaps="handled"
      automaticallyAdjustKeyboardInsets
    >
      <Text variant="title">{title}</Text>
      {children}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  scroll: { flex: 1 },
  content: { width: "100%", maxWidth: 560, alignSelf: "center", padding: 20, gap: 16 },
  centered: { flexGrow: 1, justifyContent: "center", maxWidth: 420 },
});
