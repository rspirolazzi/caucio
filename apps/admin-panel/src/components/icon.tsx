const PATHS = {
  ok: "M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM5 8.2l2 2 4-4.4",
  progress: "M8 1.5A6.5 6.5 0 1 1 1.5 8",
  warning: "M8 2 1.5 13.5h13L8 2Zm0 4.5v3m0 2v.01",
  danger: "M5 1.5h6L14.5 5v6L11 14.5H5L1.5 11V5L5 1.5Zm3 3.5v3.5m0 2v.01",
  neutral: "M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM5 8h6",
} as const;

export type Tone = keyof typeof PATHS;

/** Always next to a text that says the same: the shape and the color only help to find it. */
export function ToneIcon({ tone }: { tone: Tone }) {
  return (
    <svg
      className={tone === "progress" ? "icon icon--spin" : "icon"}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={PATHS[tone]} />
    </svg>
  );
}
