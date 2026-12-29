import { useState } from "react";
import { Button } from "@/components/button";
import { CopyText } from "@/components/copy-text";
import { Dialog } from "@/components/dialog";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { useTenant } from "@/lib/api/provider";
import type { Issued } from "@/lib/team";

/** It only exists here: neither the API nor the application can show it again. */
export function IssuedPassword({ issued, onClose }: { issued: Issued; onClose: () => void }) {
  const tenant = useTenant();
  const [leaving, setLeaving] = useState(false);
  const { email } = issued.user;

  if (leaving) {
    return (
      <Dialog
        title={t("issued.leaveTitle")}
        onClose={() => setLeaving(false)}
        actions={
          <>
            <Button variant="secondary" label={t("issued.back")} onPress={() => setLeaving(false)} />
            <Button label={t("issued.leave")} onPress={onClose} />
          </>
        }
      >
        <Text>{t("issued.leaveText", { email })}</Text>
      </Dialog>
    );
  }
  return (
    <Dialog
      title={t("issued.title", { email })}
      onClose={() => setLeaving(true)}
      actions={<Button label={t("issued.close")} onPress={() => setLeaving(true)} />}
    >
      <CopyText label={t("issued.label")} value={issued.temporary_password} />
      <Text variant="strong">{t("issued.once")}</Text>
      <Text>{t("issued.how", { tenant })}</Text>
    </Dialog>
  );
}
