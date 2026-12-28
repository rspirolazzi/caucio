"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import { Button } from "@/components/button";
import { Dialog } from "@/components/dialog";
import { ErrorNotice, Notice } from "@/components/notice";
import { type MessageKey, t } from "@/i18n";
import { onSessionLost, request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useResource } from "@/lib/api/use-resource";
import { type Operator, OperatorProvider, type Session } from "@/lib/session";
import { LoginForm } from "./login-form";

const SECTIONS: { href: string; label: MessageKey }[] = [
  { href: "/", label: "nav.home" },
  { href: "/tenants", label: "nav.tenants" },
  { href: "/operators", label: "operators.title" },
  { href: "/activity", label: "activity.title" },
];

function Navigation() {
  const pathname = usePathname();
  return (
    <nav aria-label={t("nav.label")}>
      <ul className="nav">
        {SECTIONS.map(({ href, label }) => {
          const current = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <li key={href}>
              <Link href={href} aria-current={current ? "page" : undefined}>
                {t(label)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function Header({ operator, onLogout }: { operator: Operator; onLogout: () => void }) {
  return (
    <header className="header">
      {/* `next/image` adds a `style` attribute, which the security policy blocks. */}
      <img src="/isotipo-negativo.svg" alt="Caucio" width={32} height={32} />
      <Navigation />
      <p className="header__operator">
        {operator.email}
        <span>{t(`role.${operator.role}`)}</span>
      </p>
      <Button variant="secondary" onClick={onLogout}>
        {t("session.logout")}
      </Button>
    </header>
  );
}

/** Around every page of the panel: nothing of it is shown without an active session. */
export function PanelShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { mutate: mutateAll } = useSWRConfig();
  const { data: session, error, mutate } = useResource("/auth/session", {});
  const [lost, setLost] = useState(false);
  const [logoutError, setLogoutError] = useState<ApiError | null>(null);
  const leaving = useRef(false);
  const operator = session?.stage === "active" ? session.operator : null;
  const entered = operator !== null;
  const setupPending = session?.stage === "setup";

  useEffect(
    () =>
      onSessionLost(() => {
        if (leaving.current) return;
        if (entered) setLost(true);
        else {
          const { pathname, search } = window.location;
          router.replace(`/login?next=${encodeURIComponent(pathname + search)}`);
        }
      }),
    [router, entered],
  );
  useEffect(() => {
    if (setupPending) router.replace("/setup");
  }, [router, setupPending]);

  async function logOut() {
    leaving.current = true;
    setLogoutError(null);
    try {
      await request("post", "/auth/logout", {});
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      if (failure.code !== "UNAUTHORIZED") {
        leaving.current = false;
        setLogoutError(failure);
        return;
      }
    }
    // A whole new page, so that nothing of this operator stays in memory.
    window.location.replace("/login");
  }

  function logInAgain(renewed: Session) {
    if (renewed.stage === "active" && renewed.operator.id === operator?.id) {
      setLost(false);
      void mutateAll(() => true);
    } else {
      // Another person, or an account that was reset: what is on the page is not theirs.
      window.location.replace("/");
    }
  }

  if (operator === null) {
    return (
      <main className="page">
        {error && error.status !== 401 ? (
          <ErrorNotice
            title={t("session.loadFailed")}
            error={error}
            onRetry={() => void mutate()}
          />
        ) : (
          <Notice tone="progress" title={t("session.loading")} />
        )}
      </main>
    );
  }
  return (
    <OperatorProvider value={operator}>
      <a className="skip-link" href="#content">
        {t("nav.skip")}
      </a>
      <Header operator={operator} onLogout={logOut} />
      <main className="page" id="content" tabIndex={-1}>
        {logoutError && (
          <ErrorNotice title={t("session.logoutFailed")} error={logoutError} onRetry={logOut} />
        )}
        {children}
      </main>
      {/* Over the page and not instead of it, so that nothing typed is lost. */}
      {lost && (
        <Dialog title={t("session.expiredTitle")}>
          <p>{t("session.expiredText")}</p>
          <LoginForm email={operator.email} onLogin={logInAgain} />
        </Dialog>
      )}
    </OperatorProvider>
  );
}
