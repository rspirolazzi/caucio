import { useState } from "react";
import { View } from "react-native";
import { Choice } from "@/components/choice";
import { DecisionDialog } from "@/components/decision-dialog";
import { Field } from "@/components/field";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { newKey } from "@/lib/new-key";
import {
  canBeFollowed, canBeReplaced, compareFlows, type FlowState, type StateChange, type StateFlow, stepsOf,
} from "@/lib/states";
import { FlowList } from "./flow-list";

type FlowDialogProps = {
  /** The one that the person was seeing when the dialog was opened. */
  flow: StateFlow;
  onDone: (saved: StateFlow) => void;
  onClose: () => void;
  /** Another person changed the flow, so this decision has nothing to be applied to. */
  onConflict: () => void;
};
type Looked = { change: StateChange; preview: StateFlow };

const isConflict = (problem: unknown) =>
  problem instanceof ApiError && problem.code === "STATE_CATALOG_VERSION_CONFLICT";

function useFlowRequests({ flow, onDone, onConflict }: FlowDialogProps) {
  const tenant = useTenant();
  // One for each time that the dialog shows a result: repeating it saves nothing twice.
  const [requestId, setRequestId] = useState(newKey);

  async function unlessChanged<T>(answer: Promise<T>, then: (value: T) => void) {
    try {
      then(await answer);
    } catch (problem) {
      if (!isConflict(problem)) throw problem;
      onConflict();
    }
  }

  return {
    look: (change: StateChange, show: (looked: Looked) => void) =>
      unlessChanged(
        request(tenant, "post", "/order-states/preview", {
          body: { base_version: flow.version, change },
        }),
        (preview) => {
          setRequestId(newKey());
          show({ change, preview });
        },
      ),
    save: (change: StateChange) =>
      unlessChanged(
        request(tenant, "post", "/order-states", {
          body: { base_version: flow.version, change, request_id: requestId },
        }),
        onDone,
      ),
  };
}

function Result({ flow, preview }: { flow: StateFlow; preview: StateFlow }) {
  const { added, removed } = compareFlows(flow, preview);
  return (
    <>
      <FlowList flow={preview} label={t("states.result")} added={added} />
      {removed.map(({ code, label }) => (
        <Text key={code}>{t("states.goesAway", { state: label })}</Text>
      ))}
      <Text>{t("states.onlyNew")}</Text>
    </>
  );
}

export function AddStateDialog(props: FlowDialogProps) {
  const { flow, onClose } = props;
  const { look, save } = useFlowRequests(props);
  const [label, setLabel] = useState("");
  const [replaces, setReplaces] = useState(false);
  const [place, setPlace] = useState<string | null>(null);
  const [wrong, setWrong] = useState({ label: false, place: false });
  const [looked, setLooked] = useState<Looked | null>(null);
  const places = stepsOf(flow).filter(replaces ? canBeReplaced : canBeFollowed);

  if (looked) {
    return (
      <DecisionDialog
        key="result"
        title={t("states.resultTitle")}
        action={t("states.save")}
        cancel={t("states.back")}
        failure={t("states.saveFailed")}
        uncertain={t("states.uncertain")}
        onSubmit={() => save(looked.change)}
        onClose={() => setLooked(null)}
        onRefresh={() => {}}
      >
        <Result flow={flow} preview={looked.preview} />
      </DecisionDialog>
    );
  }

  function submit() {
    const name = label.trim();
    setWrong({ label: !name, place: !place });
    if (!name || !place) return false;
    const change: StateChange = replaces
      ? { action: "replace", label: name, replaces: place }
      : { action: "add", label: name, after: place };
    return look(change, setLooked);
  }

  function choose(next: boolean) {
    setReplaces(next);
    setPlace(null);
  }

  return (
    <DecisionDialog
      key="form"
      title={t("states.addTitle")}
      action={t("states.look")}
      failure={t("states.lookFailed")}
      uncertain={t("states.nothingSaved")}
      onSubmit={submit}
      onClose={onClose}
      onRefresh={() => {}}
    >
      <Field
        label={t("states.name")}
        hint={t("states.nameHint")}
        error={wrong.label ? t("states.nameWrong") : undefined}
        value={label}
        onChangeText={setLabel}
        maxLength={128}
        autoComplete="off"
      />
      <View role="radiogroup" aria-label={t("states.kind")}>
        <Text variant="strong">{t("states.kind")}</Text>
        <Choice single label={t("states.asStep")} selected={!replaces} onPress={() => choose(false)} />
        <Choice single label={t("states.asReplacement")} selected={replaces} onPress={() => choose(true)} />
      </View>
      <Text>{t(replaces ? "states.replacementHelp" : "states.stepHelp")}</Text>
      <View role="radiogroup" aria-label={t(replaces ? "states.which" : "states.where")}>
        <Text variant="strong">{t(replaces ? "states.which" : "states.where")}</Text>
        {places.map(({ code, label: state }) => (
          <Choice
            key={code}
            single
            label={replaces ? state : t("states.after", { state })}
            selected={place === code}
            onPress={() => setPlace(code)}
          />
        ))}
        {places.length === 0 && <Text>{t("states.noneToReplace")}</Text>}
        {wrong.place && !place && (
          <Text aria-live="polite" style={{ color: colors.failed }}>
            {t("states.placeWrong")}
          </Text>
        )}
      </View>
    </DecisionDialog>
  );
}

export function RemoveStateDialog({ state, ...props }: FlowDialogProps & { state: FlowState }) {
  const { look, save } = useFlowRequests(props);
  const [looked, setLooked] = useState<Looked | null>(null);
  const { label, replaces, code } = state;
  return (
    <DecisionDialog
      key={looked ? "result" : "question"}
      danger={looked !== null}
      title={t("states.removeTitle", { state: label })}
      action={t(looked ? "states.remove" : "states.look")}
      failure={t(looked ? "states.saveFailed" : "states.lookFailed")}
      uncertain={t(looked ? "states.uncertain" : "states.nothingSaved")}
      onSubmit={() => (looked ? save(looked.change) : look({ action: "remove", code }, setLooked))}
      onClose={props.onClose}
      onRefresh={() => {}}
    >
      {looked ? (
        <Result flow={props.flow} preview={looked.preview} />
      ) : (
        <>
          <Text>{t("states.removeText")}</Text>
          {replaces && <Text>{t("states.comesBack", { state: replaces })}</Text>}
        </>
      )}
    </DecisionDialog>
  );
}
