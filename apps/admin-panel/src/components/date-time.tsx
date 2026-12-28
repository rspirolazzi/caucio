const DAY = new Intl.DateTimeFormat("es-AR", { dateStyle: "medium" });
const MOMENT = new Intl.DateTimeFormat("es-AR", { dateStyle: "medium", timeStyle: "short" });

/** In the time zone of the person. */
export function DateTime({ value, dayOnly = false }: { value: string; dayOnly?: boolean }) {
  return <time dateTime={value}>{(dayOnly ? DAY : MOMENT).format(new Date(value))}</time>;
}
