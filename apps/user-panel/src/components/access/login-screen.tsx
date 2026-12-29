import { useRouter } from "expo-router";
import { useState } from "react";
import { SafeAreaView } from "react-native-safe-area-context";
import { Screen } from "@/components/screen";
import { t } from "@/i18n";
import { destinationOf, passwordOf } from "@/lib/routes";
import { LoginForm } from "./login-form";
import { Suspended } from "./suspended";

export function LoginScreen({ tenant, next }: { tenant?: string; next?: string }) {
  const router = useRouter();
  const [suspended, setSuspended] = useState(false);
  return (
    <SafeAreaView style={{ flex: 1 }}>
      {suspended ? (
        <Suspended onRetry={() => setSuspended(false)} />
      ) : (
        <Screen title={t("login.title")} centered>
          <LoginForm
            tenant={tenant}
            onSuspended={() => setSuspended(true)}
            onLogin={(entered, me) =>
              router.replace(
                me.must_change_password ? passwordOf(entered) : destinationOf(entered, next),
              )
            }
          />
        </Screen>
      )}
    </SafeAreaView>
  );
}
