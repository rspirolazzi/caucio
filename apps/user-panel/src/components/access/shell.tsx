import { Link, Redirect, Slot, usePathname, useRouter } from "expo-router";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Platform, StyleSheet, useWindowDimensions, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useSWRConfig } from "swr";
import { Dialog } from "@/components/dialog";
import { ErrorNotice, Notice } from "@/components/notice";
import { ArrivedNotices, NoticesProvider, useNoticesLabel } from "@/components/notices";
import { Text } from "@/components/text";
import { colors, radius, TOUCH } from "@/components/theme";
import { t } from "@/i18n";
import { onAccessLost, request } from "@/lib/api/client";
import { useConnection } from "@/lib/api/connection";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { type Me, MeContext } from "@/lib/me";
import { formatTime } from "@/lib/format";
import { destinationOf, homeOf, loginOf, passwordOf, WIDE } from "@/lib/routes";
import { LoginForm } from "./login-form";
import { canOpen, canSee, MORE, type Section, sectionsOf } from "./sections";
import { Suspended } from "./suspended";

/** What fits in the bar of a narrow screen. Only one more thing needs no menu. */
function barOf(sections: Section[], pathname: string) {
  const rest = sections.filter(({ more }) => more);
  if (rest.length < 2) return sections;
  const inside = rest.some(({ path }) => pathname.endsWith(`/${path}`));
  return [...sections.filter(({ more }) => !more), { ...MORE, inside }];
}

function Navigation({ me, wide }: { me: Me; wide: boolean }) {
  const tenant = useTenant();
  const pathname = usePathname();
  const noticesLabel = useNoticesLabel();
  const sections: (Section & { inside?: boolean })[] = wide
    ? sectionsOf(me)
    : barOf(sectionsOf(me), pathname);
  return (
    <View role="navigation" aria-label={t("nav.label")} style={wide ? styles.side : styles.bottom}>
      {wide && <Text style={styles.merchant}>{me.merchant_name}</Text>}
      {sections.map(({ path, label, inside }) => {
        const current = inside || pathname.startsWith(`/${tenant}/${path}`);
        return (
          <Link
            key={path}
            href={destinationOf(tenant, `/${tenant}/${path}`)}
            aria-current={current ? "page" : undefined}
            // Android does not know `aria-current`, and the web does not accept this in a link.
            aria-selected={Platform.OS === "web" ? undefined : current}
            style={[styles.link, wide ? styles.sideLink : styles.bottomLink, current && styles.current]}
          >
            <Text variant={current ? "strong" : "body"} style={styles.linkText}>
              {path === "notices" ? noticesLabel : t(label)}
            </Text>
          </Link>
        );
      })}
    </View>
  );
}

function OfflineNotice() {
  const { offline, updatedAt } = useConnection();
  if (!offline) return null;
  const time = updatedAt && formatTime(updatedAt);
  return (
    <Notice
      tone="warning"
      title={time ? t("offline.since", { time }) : t("offline.title")}
    />
  );
}

/** Around every screen of a merchant: nothing of it is shown without a session. */
export function Shell({ onReset }: { onReset: () => void }) {
  const tenant = useTenant();
  const router = useRouter();
  const pathname = usePathname();
  const wide = useWindowDimensions().width >= WIDE;
  const { mutate: mutateAll } = useSWRConfig();
  // It is also how a closed session, a suspension or another role are noticed in any screen.
  const { data: me, error, mutate } = useResource("/me", {}, { live: true });
  const [lost, setLost] = useState<"session" | "service" | null>(null);

  const latest = useRef({ entered: false, pathname });
  useEffect(() => {
    latest.current = { entered: me !== undefined, pathname };
  });
  useEffect(
    () =>
      onAccessLost((affected, code) => {
        if (affected !== tenant) return;
        if (code === "TENANT_SUSPENDED") setLost("service");
        else if (code === "PASSWORD_CHANGE_REQUIRED") void mutate();
        else if (latest.current.entered) setLost("session");
        else {
          const filters = Platform.OS === "web" ? window.location.search : "";
          router.replace(loginOf(tenant, `${latest.current.pathname}${filters}`));
        }
      }),
    [tenant, router, mutate],
  );

  async function checkService() {
    try {
      // Not with `mutate`, which also ends well when the request fails.
      const answer = await request(tenant, "get", "/me", {});
      await mutate(answer, { revalidate: false });
      setLost((current) => (current === "service" ? null : current));
    } catch {
      // Still suspended, or the session ended meanwhile, which has its own notice.
    }
  }

  function enterAgain(_tenant: string, person: Me) {
    if (person.id === me?.id) {
      setLost(null);
      void mutateAll(() => true);
      return;
    }
    // What is behind was opened by somebody else.
    router.replace(homeOf(tenant));
    onReset();
  }

  if (lost === "service") {
    return (
      <SafeAreaView style={styles.page}>
        <Suspended onRetry={checkService} />
      </SafeAreaView>
    );
  }
  if (!me) {
    const failed = error && error.code !== "UNAUTHORIZED";
    return (
      <SafeAreaView style={[styles.page, styles.waiting]}>
        {failed ? (
          <ErrorNotice
            title={t("session.loadFailed")}
            error={error}
            onRetry={() => void mutate()}
          />
        ) : (
          <View role="status" style={styles.loading}>
            <ActivityIndicator color={colors.primary} aria-hidden />
            <Text>{t("common.loading")}</Text>
          </View>
        )}
      </SafeAreaView>
    );
  }
  const inPassword = pathname === `/${tenant}/password`;
  if (me.must_change_password && !inPassword) return <Redirect href={passwordOf(tenant)} />;
  if (!me.must_change_password && inPassword) return <Redirect href={homeOf(tenant)} />;
  if (!canOpen(me, tenant, pathname)) return <Redirect href={homeOf(tenant)} />;
  return (
    <MeContext value={me}>
      <NoticesProvider enabled={!me.must_change_password && canSee(me, "write")}>
        <SafeAreaView style={[styles.page, wide ? styles.row : styles.column]}>
          {!me.must_change_password && <Navigation me={me} wide={wide} />}
          <View style={styles.content}>
            <OfflineNotice />
            <Slot />
            <ArrivedNotices />
          </View>
        </SafeAreaView>
      </NoticesProvider>
      {/* Over the screen and not instead of it, so that nothing typed is lost. */}
      {lost === "session" && (
        <Dialog title={t("session.expiredTitle")} onClose={() => {}} actions={null}>
          <Text>{t("session.expiredText")}</Text>
          <LoginForm
            again
            tenant={tenant}
            email={me.email}
            onLogin={enterAgain}
            onSuspended={() => setLost("service")}
          />
        </Dialog>
      )}
    </MeContext>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: colors.neutral50 },
  row: { flexDirection: "row" },
  // Reversed, so that the navigation is first for a keyboard and a screen reader too.
  column: { flexDirection: "column-reverse" },
  waiting: { padding: 20, justifyContent: "center" },
  loading: { alignItems: "center", gap: 12 },
  content: { flex: 1 },
  side: { width: 220, padding: 16, gap: 4, backgroundColor: colors.ink },
  bottom: { flexDirection: "row", backgroundColor: colors.ink },
  merchant: { color: colors.white, fontSize: 18, paddingHorizontal: 12, paddingBottom: 16 },
  link: { minHeight: TOUCH, padding: 10 },
  sideLink: { borderRadius: radius },
  bottomLink: { flex: 1, textAlign: "center" },
  current: { backgroundColor: colors.primary },
  linkText: { color: colors.white },
});
