/** The values of `brand/tokens/tokens.css`. */
export const colors = {
  ink: "#0A1F33",
  primary: "#0B4F6C",
  accent: "#00BFA6",
  white: "#FFFFFF",
  neutral50: "#F7F9FC",
  neutral100: "#EEF2F7",
  neutral200: "#DDE4EC",
  neutral400: "#98A2B3",
  neutral600: "#475467",
  neutral900: "#101828",
  created: "#3B82F6",
  preparation: "#F59E0B",
  ready: "#8B5CF6",
  transit: "#06B6D4",
  delivered: "#10B981",
  cancelled: "#EF4444",
  failed: "#B91C1C",
} as const;

/** 12 %, as the brand asks for the background of a state. */
export const tint = (color: string) => `${color}1F`;

/** Android does not combine a family with a weight: each file is a family. */
export const fonts = {
  body: "Inter_400Regular",
  strong: "Inter_600SemiBold",
  display: "SpaceGrotesk_700Bold",
  mono: "JetBrainsMono_400Regular",
} as const;

/** The least that a finger can touch. */
export const TOUCH = 44;
export const radius = 8;
