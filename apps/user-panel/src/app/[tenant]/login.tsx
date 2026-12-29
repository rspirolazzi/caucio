import { useLocalSearchParams } from "expo-router";
import { LoginScreen } from "@/components/access/login-screen";

export default function TenantLogin() {
  const { tenant, next } = useLocalSearchParams<{ tenant: string; next?: string }>();
  return <LoginScreen tenant={tenant} next={next} />;
}
