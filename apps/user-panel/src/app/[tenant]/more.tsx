import { Link } from "expo-router";
import { StyleSheet, View } from "react-native";
import { sectionsOf } from "@/components/access/sections";
import { Screen } from "@/components/screen";
import { Text } from "@/components/text";
import { colors, radius, TOUCH } from "@/components/theme";
import { t } from "@/i18n";
import { useTenant } from "@/lib/api/provider";
import { useMe } from "@/lib/me";
import { destinationOf } from "@/lib/routes";

/** What does not fit in the bar of a narrow screen. */
export default function More() {
  const tenant = useTenant();
  const sections = sectionsOf(useMe()).filter(({ more }) => more);
  return (
    <Screen title={t("more.title")}>
      <View style={styles.links}>
        {sections.map(({ path, label }) => (
          <Link key={path} href={destinationOf(tenant, `/${tenant}/${path}`)} style={styles.link}>
            <Text variant="strong">{t(label)}</Text>
          </Link>
        ))}
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  links: { gap: 10 },
  link: {
    minHeight: TOUCH,
    padding: 14,
    borderWidth: 1,
    borderRadius: radius,
    borderColor: colors.neutral200,
    backgroundColor: colors.white,
  },
});
