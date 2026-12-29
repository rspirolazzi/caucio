import { Slot } from "expo-router";
import type { ReactNode } from "react";
import { Platform, StyleSheet, useWindowDimensions, View } from "react-native";
import { WIDE } from "@/lib/routes";
import { Text } from "./text";
import { colors } from "./theme";

type ListLayoutProps = {
  /** Whether something of the list is open. */
  open: boolean;
  /** `visible` is false while what is open covers it. */
  list: (visible: boolean) => ReactNode;
};

/** The list stays mounted under what is open, so that going back finds it where it was. */
export function ListLayout({ open, list }: ListLayoutProps) {
  const wide = useWindowDimensions().width >= WIDE;
  const covered = open && !wide;
  return (
    <View role="main" style={[styles.page, wide && styles.wide]}>
      <View style={[wide ? styles.side : styles.page, covered && styles.covered]} aria-hidden={covered}>
        {list(!covered)}
      </View>
      <View style={wide ? styles.detail : covered ? styles.over : styles.none}>
        <Slot />
      </View>
    </View>
  );
}

/** What is next to the list before opening anything. */
export function NothingOpen({ text }: { text: string }) {
  if (useWindowDimensions().width < WIDE) return null;
  return (
    <View style={styles.nothing}>
      <Text>{text}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1 },
  wide: { flexDirection: "row" },
  side: { width: 400, borderRightWidth: 1, borderRightColor: colors.neutral200 },
  // The web keeps the scroll of something invisible, but not of something that is not displayed.
  covered: Platform.OS === "web" ? ({ visibility: "hidden" } as object) : {},
  detail: { flex: 1 },
  over: { ...StyleSheet.absoluteFill, backgroundColor: colors.neutral50 },
  none: { display: "none" },
  nothing: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24 },
});
