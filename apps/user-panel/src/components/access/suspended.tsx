import { useEffect, useState } from "react";
import { Button } from "@/components/button";
import { Screen } from "@/components/screen";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { loadSupportContact } from "@/lib/config";

/** Instead of any other screen, so that no data of the merchant is seen. */
export function Suspended({ onRetry }: { onRetry: () => void }) {
  const [contact, setContact] = useState("");
  useEffect(() => {
    void loadSupportContact().then(setContact);
  }, []);
  return (
    <Screen title={t("suspended.title")} centered>
      <Text>{t("suspended.text")}</Text>
      <Text variant="strong" selectable>
        {contact ? t("suspended.contact", { contact }) : t("suspended.noContact")}
      </Text>
      <Button variant="secondary" label={t("common.retry")} onPress={onRetry} />
    </Screen>
  );
}
