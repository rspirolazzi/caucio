import { StyleSheet, View } from "react-native";
import { Choice } from "@/components/choice";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { type Role, ROLES } from "@/lib/team";

export function RoleChoice({ value, onChange }: { value: Role; onChange: (role: Role) => void }) {
  return (
    <View role="radiogroup" aria-label={t("users.roleLabel")}>
      <Text variant="strong">{t("users.roleLabel")}</Text>
      {ROLES.map((role) => (
        <View key={role}>
          <Choice
            single
            label={t(`role.${role}`)}
            selected={value === role}
            onPress={() => onChange(role)}
          />
          <Text variant="small" style={styles.help}>
            {t(`roleHelp.${role}`)}
          </Text>
        </View>
      ))}
    </View>
  );
}

// Under the text of the choice, and not under its box.
const styles = StyleSheet.create({ help: { paddingLeft: 32, marginTop: -8 } });
