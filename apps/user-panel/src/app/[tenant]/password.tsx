import { useRouter } from "expo-router";
import { PasswordForm } from "@/components/access/password-form";
import { Screen } from "@/components/screen";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { homeOf } from "@/lib/routes";

/** The only screen of who still has a temporary password. */
export default function NewPassword() {
  const tenant = useTenant();
  const router = useRouter();
  const { mutate } = useResource("/me", {});
  return (
    <Screen title={t("password.firstTitle")} centered>
      <Text>{t("password.firstText")}</Text>
      <PasswordForm
        temporary
        onChanged={async () => {
          await mutate();
          router.replace(homeOf(tenant));
        }}
      />
    </Screen>
  );
}
