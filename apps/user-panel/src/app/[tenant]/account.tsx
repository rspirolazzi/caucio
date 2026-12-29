import { useRouter } from "expo-router";
import { useState } from "react";
import { StyleSheet, View } from "react-native";
import { PasswordForm } from "@/components/access/password-form";
import { Preferences } from "@/components/access/preferences";
import { Button } from "@/components/button";
import { Dialog } from "@/components/dialog";
import { ErrorNotice, Notice } from "@/components/notice";
import { Screen } from "@/components/screen";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { useMe } from "@/lib/me";
import { loginOf } from "@/lib/routes";
import { deleteToken, loadToken } from "@/lib/storage";

export default function Account() {
  const tenant = useTenant();
  const router = useRouter();
  const me = useMe();
  const [changed, setChanged] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [closing, setClosing] = useState<"/session" | "/sessions" | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  async function close(which: "/session" | "/sessions") {
    setConfirming(false);
    setClosing(which);
    setError(null);
    try {
      const token = await loadToken(tenant);
      await request(tenant, "delete", which, {});
      if (token) await deleteToken(tenant, token);
      router.replace(loginOf(tenant));
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      // It was already closed: the shell asks to enter.
      if (failure.code !== "UNAUTHORIZED") setError(failure);
      setClosing(null);
    }
  }

  return (
    <Screen title={t("account.title")}>
      <View>
        <Text variant="strong">{me.merchant_name}</Text>
        <Text>{me.email}</Text>
        <Text variant="small">{t(`role.${me.role}`)}</Text>
      </View>
      {/* Who can only read has no notices. */}
      {me.role !== "read" && (
        <View style={styles.section}>
          <Text variant="heading">{t("notices.title")}</Text>
          <Preferences />
        </View>
      )}
      <View style={styles.section}>
        <Text variant="heading">{t("password.title")}</Text>
        {changed && <Notice tone="success" title={t("password.changed")} />}
        <PasswordForm onChanged={() => setChanged(true)} />
      </View>
      <View style={styles.section}>
        <Text variant="heading">{t("sessions.title")}</Text>
        {error && <ErrorNotice title={t("sessions.failed")} error={error} />}
        <Button
          variant="secondary"
          label={t("sessions.close")}
          busy={closing === "/session"}
          needsConnection
          onPress={() => close("/session")}
        />
        <Button
          variant="secondary"
          label={t("sessions.closeAll")}
          busy={closing === "/sessions"}
          needsConnection
          onPress={() => setConfirming(true)}
        />
      </View>
      {confirming && (
        <Dialog
          title={t("sessions.confirmTitle")}
          onClose={() => setConfirming(false)}
          actions={
            <>
              <Button
                variant="secondary"
                label={t("common.cancel")}
                onPress={() => setConfirming(false)}
              />
              <Button
                variant="danger"
                label={t("sessions.closeAll")}
                onPress={() => close("/sessions")}
              />
            </>
          }
        >
          <Text>{t("sessions.confirmText")}</Text>
        </Dialog>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  section: { gap: 12, paddingTop: 16, borderTopWidth: 1, borderTopColor: colors.neutral200 },
});
