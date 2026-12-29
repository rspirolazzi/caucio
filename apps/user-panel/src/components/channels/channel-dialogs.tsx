import { useState } from "react";
import { Button } from "@/components/button";
import { DecisionDialog } from "@/components/decision-dialog";
import { Dialog } from "@/components/dialog";
import { Field } from "@/components/field";
import { Notice } from "@/components/notice";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { useTenant } from "@/lib/api/provider";
import {
  type Channel, type ChannelCode, FIELDS, findWrong, initialValues, isDestination, reasonText,
  senderChannel, type TestResult, toCredentials, type Values,
} from "@/lib/channels";
import { useMe } from "@/lib/me";

type ChannelDialogProps = {
  channel: ChannelCode;
  onDone: () => void;
  onClose: () => void;
  onRefresh: () => void;
};

/** The values are only here, and they are gone when it closes. */
export function CredentialsDialog({
  channel, replace, onDone, onClose, onRefresh,
}: ChannelDialogProps & { replace: boolean }) {
  const tenant = useTenant();
  const [values, setValues] = useState<Values>(() => initialValues(channel));
  const [wrong, setWrong] = useState<Values>({});
  const [leaving, setLeaving] = useState(false);
  const name = senderChannel(channel);
  const initial = initialValues(channel);
  const written = Object.entries(values).some(([field, value]) => value !== initial[field]);

  function submit() {
    const found = findWrong(channel, values);
    setWrong(found);
    if (Object.keys(found).length) return false;
    const body = toCredentials(channel, values);
    return request(tenant, "put", "/notification-channels/{channel}/credentials", {
      path: { channel }, body,
    }).then(onDone);
  }

  if (leaving) {
    return (
      <Dialog
        title={t("channels.leaveTitle")}
        onClose={() => setLeaving(false)}
        actions={
          <>
            <Button variant="secondary" label={t("channels.leaveBack")} onPress={() => setLeaving(false)} />
            <Button variant="danger" label={t("channels.leave")} onPress={onClose} />
          </>
        }
      >
        <Text>{t("channels.leaveText")}</Text>
      </Dialog>
    );
  }
  return (
    <DecisionDialog
      title={t(replace ? "channels.replaceTitle" : "channels.loadTitle", { channel: name })}
      action={t("channels.save")}
      failure={t("channels.saveFailed")}
      uncertain={t("channels.uncertain")}
      onSubmit={submit}
      onClose={() => (written ? setLeaving(true) : onClose())}
      onRefresh={onRefresh}
    >
      <Text>{t(`channels.${channel}Help`)}</Text>
      {replace && <Text>{t("channels.replaceText")}</Text>}
      {FIELDS[channel].map(({ name: field, label, hint, secret, keyboard, max }) => (
        <Field
          key={field}
          label={t(label)}
          hint={hint && t(hint)}
          error={wrong[field]}
          value={values[field]}
          onChangeText={(value) => setValues((before) => ({ ...before, [field]: value }))}
          secureTextEntry={secret}
          inputMode={keyboard}
          maxLength={max}
          autoCapitalize="none"
          autoCorrect={false}
          // Or the browser would offer here the password of this application.
          autoComplete={secret ? "new-password" : "off"}
        />
      ))}
    </DecisionDialog>
  );
}

export function TestDialog({
  channel, paused, onClose,
}: Pick<ChannelDialogProps, "channel" | "onClose"> & { paused: boolean }) {
  const tenant = useTenant();
  const { email } = useMe();
  const [destination, setDestination] = useState(channel === "email" ? email : "");
  const [wrong, setWrong] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);

  function submit() {
    const invalid = !isDestination(channel, destination);
    setWrong(invalid);
    setResult(null);
    if (invalid) return false;
    return request(tenant, "post", "/notification-channels/{channel}/test-message", {
      path: { channel }, body: { destination: destination.trim() },
    }).then(setResult);
  }

  return (
    <DecisionDialog
      title={t("channels.testTitle", { channel: senderChannel(channel) })}
      action={t(result ? "channels.testAgain" : "channels.testSend")}
      cancel={result ? t("channels.close") : undefined}
      failure={t("channels.testFailed")}
      uncertain={t("channels.testUncertain")}
      onSubmit={submit}
      onClose={onClose}
      onRefresh={() => {}}
    >
      {result?.status === "delivered" && (
        <Notice tone="success" title={t("channels.testDelivered")}>
          <Text>{t("channels.testCheck")}</Text>
        </Notice>
      )}
      {result?.status === "sent" && (
        <Notice tone="info" title={t("channels.testSent")}>
          <Text>{t("channels.testSentText")}</Text>
        </Notice>
      )}
      {result && result.status !== "delivered" && result.status !== "sent" && (
        <Notice tone="danger" title={t("channels.testRejected")}>
          <Text>{reasonText(result.reason) ?? t("deliveryReason.other")}</Text>
        </Notice>
      )}
      {paused && <Text>{t("channels.testPaused")}</Text>}
      <Field
        label={t(`channels.${channel}Destination`)}
        hint={channel === "email" ? undefined : t(`channels.${channel}DestinationHint`)}
        error={wrong ? t(`channels.${channel}DestinationWrong`) : undefined}
        value={destination}
        onChangeText={setDestination}
        inputMode={channel === "email" ? "email" : channel === "sms" ? "tel" : "text"}
        autoCapitalize="none"
        autoCorrect={false}
        autoComplete="off"
        maxLength={255}
      />
    </DecisionDialog>
  );
}

export function RemoveDialog({ channel, onDone, ...rest }: ChannelDialogProps) {
  const tenant = useTenant();
  const name = senderChannel(channel);
  return (
    <DecisionDialog
      {...rest}
      danger
      title={t("channels.removeTitle", { channel: name })}
      action={t("channels.remove")}
      failure={t("channels.removeFailed")}
      uncertain={t("channels.uncertain")}
      onSubmit={() =>
        request(tenant, "delete", "/notification-channels/{channel}/credentials", {
          path: { channel },
        }).then(onDone)
      }
    >
      <Text>{t("channels.removeText", { channel: name })}</Text>
      {channel === "telegram" && <Text>{t("channels.removeTelegram")}</Text>}
    </DecisionDialog>
  );
}

export const isBuyerChannel = (channel: Channel): channel is Channel & { channel: ChannelCode } =>
  channel.channel !== "in_app";
