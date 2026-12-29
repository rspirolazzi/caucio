import { useState } from "react";
import { ActivityIndicator, Platform, View } from "react-native";
import { Button } from "@/components/button";
import { Choice } from "@/components/choice";
import { ErrorNotice } from "@/components/notice";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { useConnection } from "@/lib/api/connection";
import { ApiError } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { playNotice } from "@/lib/sound";

type Values = components["schemas"]["Preferences"];

/** How each person learns about something, besides seeing it in the application. */
export function Preferences() {
  const tenant = useTenant();
  const { offline } = useConnection();
  const { data, error, mutate } = useResource("/me/preferences", {});
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);

  async function save(changes: Partial<Values>) {
    if (!data || saving) return;
    setSaving(true);
    setFailure(null);
    // Now and not after the answer: a browser only lets it sound because of the touch.
    if (changes.sound_enabled) void playNotice();
    try {
      const saved = await request(tenant, "put", "/me/preferences", { body: { ...data, ...changes } });
      await mutate(saved, { revalidate: false });
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setFailure(problem);
    } finally {
      setSaving(false);
    }
  }

  if (!data) {
    if (!error) return <ActivityIndicator color={colors.primary} aria-label={t("common.loading")} />;
    return <ErrorNotice title={t("preferences.loadFailed")} error={error} onRetry={() => void mutate()} />;
  }
  const disabled = saving || offline;
  return (
    <>
      {failure && <ErrorNotice title={t("preferences.failed")} error={failure} />}
      <Choice
        label={t("preferences.email")}
        selected={data.email_enabled}
        disabled={disabled}
        onPress={() => void save({ email_enabled: !data.email_enabled })}
      />
      <Choice
        label={t("preferences.sound")}
        selected={data.sound_enabled}
        disabled={disabled}
        onPress={() => void save({ sound_enabled: !data.sound_enabled })}
      />
      <Text variant="small">
        {t(Platform.OS === "web" ? "preferences.soundWeb" : "preferences.soundPhone")}
      </Text>
      {data.sound_enabled && (
        <View style={{ flexDirection: "row" }}>
          <Button
            variant="secondary"
            label={t("preferences.soundTest")}
            onPress={() => void playNotice()}
          />
        </View>
      )}
    </>
  );
}
