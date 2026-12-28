import { type Tone, ToneIcon } from "./icon";

export function Status({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className={`status tone-${tone}`}>
      <ToneIcon tone={tone} />
      {label}
    </span>
  );
}

/** Never with the colors of the platforms: see `brand/brand.md`. */
export function Chip({ label }: { label: string }) {
  return <span className="chip">{label}</span>;
}
