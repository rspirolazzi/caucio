import { useRouter } from "expo-router";
import { StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import { Text } from "@/components/text";
import { t } from "@/i18n";

export default function NotFound() {
  const router = useRouter();
  return (
    <View role="main" style={styles.page}>
      <Text variant="title">{t("notFound.title")}</Text>
      <Button label={t("notFound.home")} onPress={() => router.replace("/")} />
    </View>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, alignItems: "center", justifyContent: "center", gap: 16, padding: 16 },
});
