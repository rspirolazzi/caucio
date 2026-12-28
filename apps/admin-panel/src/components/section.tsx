import { type ReactNode, useId } from "react";
import type { SWRResponse } from "swr";
import { t } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { ErrorNotice } from "./notice";
import { Status } from "./status";

type SectionProps = { title: string; action?: ReactNode; children: ReactNode };

export function Section({ title, action, children }: SectionProps) {
  const id = useId();
  return (
    <section className="section" aria-labelledby={id}>
      <div className="section__head">
        <h2 id={id}>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

type LoadedProps<Data> = {
  resource: SWRResponse<Data, ApiError>;
  /** What could not be read, and from where. */
  failed: string;
  children: (data: Data) => ReactNode;
};

/** Each section waits and fails on its own, and never shows a failure as if there was no data. */
export function Loaded<Data>({ resource, failed, children }: LoadedProps<Data>) {
  const { data, error, isValidating, mutate } = resource;
  return (
    <>
      {error && (
        <ErrorNotice
          title={failed}
          error={error}
          busy={isValidating}
          onRetry={() => void mutate()}
        />
      )}
      {data === undefined && !error && (
        <p role="status">
          <Status tone="progress" label={t("common.loading")} />
        </p>
      )}
      {data !== undefined && children(data)}
    </>
  );
}

/** Names and values. */
export function Details({ items }: { items: [name: string, value: ReactNode][] }) {
  return (
    <dl className="details">
      {items.map(([name, value]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
