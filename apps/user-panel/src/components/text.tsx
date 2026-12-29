import { Text as NativeText, type TextProps as NativeTextProps, StyleSheet } from "react-native";
import { colors, fonts } from "./theme";

type TextProps = NativeTextProps & {
  variant?: "body" | "strong" | "small" | "title" | "heading" | "mono";
};

export function Text({ variant = "body", style, ...props }: TextProps) {
  return (
    <NativeText
      role={variant === "title" || variant === "heading" ? "heading" : undefined}
      aria-level={variant === "title" ? 1 : variant === "heading" ? 2 : undefined}
      {...props}
      style={[styles.base, styles[variant], style]}
    />
  );
}

const styles = StyleSheet.create({
  base: { color: colors.neutral900, fontFamily: fonts.body, fontSize: 16, lineHeight: 24 },
  body: {},
  strong: { fontFamily: fonts.strong },
  small: { color: colors.neutral600, fontSize: 14, lineHeight: 20 },
  title: { fontFamily: fonts.display, fontSize: 24, lineHeight: 32 },
  heading: { fontFamily: fonts.strong, fontSize: 18, lineHeight: 28 },
  mono: { fontFamily: fonts.mono, fontSize: 14, lineHeight: 20 },
});
