import { useState } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import { ErrorNotice, Notice } from "@/components/notice";
import { Screen } from "@/components/screen";
import { FlowList } from "@/components/states/flow-list";
import { AddStateDialog, RemoveStateDialog } from "@/components/states/state-dialogs";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";
import type { FlowState, StateFlow } from "@/lib/states";

/** The flow stays as it was when it was opened, although the screen receives another one. */
type Open = { flow: StateFlow; state: FlowState | null };

export default function States() {
  const { data, error, mutate } = useResource("/order-states", {});
  const [open, setOpen] = useState<Open | null>(null);
  const [outcome, setOutcome] = useState<"saved" | "conflict" | null>(null);

  function start(next: Open) {
    setOutcome(null);
    setOpen(next);
  }

  function save(saved: StateFlow) {
    setOpen(null);
    setOutcome("saved");
    // The answer is already the new flow.
    void mutate(saved, { revalidate: false });
  }

  function reject() {
    setOpen(null);
    setOutcome("conflict");
    void mutate();
  }

  const dialog = open && {
    flow: open.flow,
    onDone: save,
    onConflict: reject,
    onClose: () => setOpen(null),
  };

  return (
    <Screen title={t("states.title")}>
      <Text>{t("states.intro")}</Text>
      {error && <ErrorNotice title={t("states.failed")} error={error} onRetry={() => void mutate()} />}
      {outcome === "saved" && (
        <Notice tone="success" title={t("states.saved")}>
          <Text>{t("states.onlyNew")}</Text>
        </Notice>
      )}
      {outcome === "conflict" && (
        <Notice tone="danger" title={t("states.conflict")}>
          <Text>{t("states.conflictText")}</Text>
        </Notice>
      )}
      {!data && !error && <ActivityIndicator color={colors.primary} aria-label={t("common.loading")} />}
      {data && (
        <>
          <FlowList
            flow={data}
            label={t("states.title")}
            action={(state) =>
              state.kind === "custom" && (
                <Button
                  variant="secondary"
                  label={t("states.remove")}
                  accessibilityLabel={t("states.removeOf", { state: state.label })}
                  needsConnection
                  onPress={() => start({ flow: data, state })}
                />
              )
            }
          />
          <Text>{t("states.closures")}</Text>
          <View style={styles.actions}>
            <Button label={t("states.add")} needsConnection onPress={() => start({ flow: data, state: null })} />
          </View>
        </>
      )}
      {dialog && !open.state && <AddStateDialog {...dialog} />}
      {dialog && open.state && <RemoveStateDialog {...dialog} state={open.state} />}
    </Screen>
  );
}

const styles = StyleSheet.create({ actions: { flexDirection: "row" } });
