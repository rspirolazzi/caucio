import { t } from "@/i18n";
import { Button } from "./button";

type PagerProps = { next?: string | null; cursors: string[]; onMove: (cursors: string[]) => void };

/** Each page is only known by the one before, so it keeps the way back. */
export function Pager({ next, cursors, onMove }: PagerProps) {
  if (!next && cursors.length === 0) return null;
  return (
    <nav className="pages" aria-label={t("tenants.pages")}>
      {cursors.length > 0 && (
        <Button variant="secondary" onClick={() => onMove(cursors.slice(0, -1))}>
          {t("tenants.previous")}
        </Button>
      )}
      <span role="status">{t("common.page", { page: cursors.length + 1 })}</span>
      {next && (
        <Button variant="secondary" onClick={() => onMove([...cursors, next])}>
          {t("tenants.next")}
        </Button>
      )}
    </nav>
  );
}
