import type { ReactNode } from "react";
import { Modal, ScrollView, StyleSheet, View } from "react-native";
import { Text } from "./text";
import { colors, radius } from "./theme";

type DialogProps = {
  title: string;
  children?: ReactNode;
  /** The buttons. The one that acts names the action, never "Aceptar". */
  actions: ReactNode;
  /** Escape, or the back button of a phone. */
  onClose: () => void;
};

/** Shown while it is mounted. It keeps the focus inside, and returns it when it closes. */
export function Dialog({ title, children, actions, onClose }: DialogProps) {
  return (
    <Modal transparent visible animationType="none" onRequestClose={onClose} aria-label={title}>
      <View style={styles.backdrop}>
        <View style={styles.dialog}>
          <ScrollView contentContainerStyle={styles.content}>
            <Text variant="title">{title}</Text>
            {children}
          </ScrollView>
          {actions && <View style={styles.actions}>{actions}</View>}
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    padding: 16,
    backgroundColor: "rgba(10, 31, 51, 0.6)",
  },
  dialog: {
    width: "100%",
    maxWidth: 480,
    maxHeight: "100%",
    borderRadius: radius * 1.5,
    backgroundColor: colors.white,
  },
  content: { padding: 20, gap: 12 },
  actions: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "flex-end",
    gap: 12,
    padding: 20,
    paddingTop: 4,
  },
});
