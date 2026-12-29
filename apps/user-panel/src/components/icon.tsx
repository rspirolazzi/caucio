import { Text } from "react-native";
import { fonts } from "./theme";

// Characters of Inter, so that they need no other file.
const SIGNS = {
  dot: "●",
  progress: "↻",
  box: "◆",
  arrow: "→",
  check: "✓",
  cross: "×",
  alert: "!",
} as const;

export type Sign = keyof typeof SIGNS;

/** Always next to a text that says the same: the shape and the color only help to find it. */
export function Icon({ sign, color, size = 16 }: { sign: Sign; color: string; size?: number }) {
  return (
    <Text
      aria-hidden
      style={{ color, fontFamily: fonts.strong, fontSize: size, lineHeight: size * 1.25 }}
    >
      {SIGNS[sign]}
    </Text>
  );
}
