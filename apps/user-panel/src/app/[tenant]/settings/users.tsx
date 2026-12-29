import { useRouter } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { useSWRConfig } from "swr";
import { Button } from "@/components/button";
import { ErrorNotice, Notice } from "@/components/notice";
import { Screen } from "@/components/screen";
import { IssuedPassword } from "@/components/team/issued-password";
import { AddDialog, ResetDialog, RevokeDialog, RoleDialog } from "@/components/team/team-dialogs";
import { Text } from "@/components/text";
import { colors, radius } from "@/components/theme";
import { t } from "@/i18n";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { useMe } from "@/lib/me";
import { loginOf } from "@/lib/routes";
import { deleteToken, loadToken } from "@/lib/storage";
import { describeStatus, type Issued, isCurrent, isLastAdmin, type User } from "@/lib/team";

type Decision =
  | { what: "add"; user?: User }
  | { what: "role" | "revoke" | "reset"; user: User };

export default function Users() {
  const tenant = useTenant();
  const router = useRouter();
  const me = useMe();
  const { mutate: mutateAll } = useSWRConfig();
  // Live, because it also tells who already entered.
  const { data, error, mutate } = useResource("/users", {}, { live: true });
  const [decision, setDecision] = useState<Decision | null>(null);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [done, setDone] = useState<string | null>(null);

  function decide(next: Decision) {
    setDone(null);
    setDecision(next);
  }

  function finish(text: string | null) {
    setDecision(null);
    setDone(text);
    void mutate();
  }

  function issue(result: Issued) {
    finish(null);
    setIssued(result);
  }

  async function revoked(user: User) {
    if (user.id !== me.id) return finish(t("users.revokeDone", { email: user.email }));
    const token = await loadToken(tenant);
    if (token) await deleteToken(tenant, token);
    router.replace(loginOf(tenant));
  }

  const users = data?.items ?? [];
  const current = users.filter(isCurrent);
  const gone = users.filter((user) => !isCurrent(user));
  const full = data !== undefined && current.length >= data.limit;
  const shared = { onClose: () => setDecision(null), onRefresh: () => void mutate() };

  return (
    <Screen title={t("users.title")}>
      {error && <ErrorNotice title={t("users.failed")} error={error} onRetry={() => void mutate()} />}
      {done && <Notice tone="success" title={done} />}
      {!data && !error && <ActivityIndicator color={colors.primary} aria-label={t("common.loading")} />}
      {data && (
        <>
          <Text>{t("users.count", { used: current.length, limit: data.limit })}</Text>
          {full ? (
            <Text>{t("users.full")}</Text>
          ) : (
            <Button label={t("users.add")} needsConnection onPress={() => decide({ what: "add" })} />
          )}
          <View role="list" aria-label={t("users.title")} style={styles.list}>
            {current.map((user) => {
              const last = isLastAdmin(user, users);
              const button = (what: "role" | "revoke" | "reset") => (
                <Button
                  variant="secondary"
                  label={t(`users.${what}`)}
                  accessibilityLabel={t("users.actionOf", { action: t(`users.${what}`), email: user.email })}
                  needsConnection
                  onPress={() => decide({ what, user })}
                />
              );
              return (
                <View key={user.id} role="listitem" style={styles.card}>
                  <Text variant="strong">{user.email}</Text>
                  <Text>
                    {t(`role.${user.role}`)}
                    {user.id === me.id && ` · ${t("users.you")}`}
                  </Text>
                  <Text variant="small">{describeStatus(user)}</Text>
                  {last && <Text variant="small">{t("users.lastAdmin")}</Text>}
                  <View style={styles.actions}>
                    {!last && button("role")}
                    {/* The own one is changed in the account. */}
                    {user.id !== me.id && button("reset")}
                    {!last && button("revoke")}
                  </View>
                </View>
              );
            })}
          </View>
          {gone.length > 0 && (
            <>
              <Text variant="heading">{t("users.gone")}</Text>
              <View role="list" aria-label={t("users.gone")} style={styles.list}>
                {gone.map((user) => (
                  <View key={user.id} role="listitem" style={styles.card}>
                    <Text variant="strong">{user.email}</Text>
                    <Text variant="small">{describeStatus(user)}</Text>
                    {!full && (
                      <View style={styles.actions}>
                        <Button
                          variant="secondary"
                          label={t("users.return")}
                          accessibilityLabel={t("users.actionOf", { action: t("users.return"), email: user.email })}
                          needsConnection
                          onPress={() => decide({ what: "add", user })}
                        />
                      </View>
                    )}
                  </View>
                ))}
              </View>
            </>
          )}
        </>
      )}
      {decision?.what === "add" && <AddDialog {...shared} user={decision.user} onDone={issue} />}
      {decision?.what === "reset" && <ResetDialog {...shared} user={decision.user} onDone={issue} />}
      {decision?.what === "role" && (
        <RoleDialog
          {...shared}
          user={decision.user}
          onDone={(user) => {
            finish(t("users.roleDone", { email: user.email, role: t(`role.${user.role}`) }));
            if (user.id === me.id) {
              void mutateAll((key) => typeof key === "string" && key.startsWith('["/me",'));
            }
          }}
        />
      )}
      {decision?.what === "revoke" && (
        <RevokeDialog {...shared} user={decision.user} onDone={() => void revoked(decision.user)} />
      )}
      {issued && <IssuedPassword issued={issued} onClose={() => setIssued(null)} />}
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { gap: 12 },
  card: {
    padding: 14,
    gap: 4,
    borderWidth: 1,
    borderRadius: radius,
    borderColor: colors.neutral200,
    backgroundColor: colors.white,
  },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 8 },
});
