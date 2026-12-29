import { useState } from "react";
import { View } from "react-native";
import { Button } from "@/components/button";
import { Choice } from "@/components/choice";
import { Dialog } from "@/components/dialog";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { channelName } from "@/components/status";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";
import { type OrderFilter, parseDay, type Period, PERIODS, showDay } from "@/lib/orders";

type OrderFiltersProps = {
  filter: OrderFilter;
  onApply: (filter: OrderFilter) => void;
  onClose: () => void;
};

const toggle = (codes: string[], code: string) =>
  codes.includes(code) ? codes.filter((one) => one !== code) : [...codes, code];

export function OrderFilters({ filter, onApply, onClose }: OrderFiltersProps) {
  const { data, error, mutate } = useResource("/orders/filters", {});
  const [status, setStatus] = useState(filter.status);
  const [channel, setChannel] = useState(filter.channel);
  const [when, setWhen] = useState<Period | "chosen" | null>(filter.period ?? (filter.from || filter.to ? "chosen" : null));
  const [from, setFrom] = useState(showDay(filter.from));
  const [to, setTo] = useState(showDay(filter.to));
  const [wrong, setWrong] = useState<{ from?: string; to?: string }>({});

  function apply() {
    const days = { from: from.trim() ? parseDay(from) : null, to: to.trim() ? parseDay(to) : null };
    if (when === "chosen") {
      const found = {
        from: from.trim() && !days.from ? t("filters.dayWrong") : undefined,
        to: to.trim() && !days.to ? t("filters.dayWrong") : undefined,
      };
      if (days.from && days.to && days.from > days.to) found.to = t("filters.dayOrder");
      setWrong(found);
      if (found.from || found.to) return;
    }
    onApply({
      ...filter,
      status,
      channel,
      ...(when === "chosen" ? { period: null, ...days } : { period: when, from: null, to: null }),
    });
  }

  return (
    <Dialog
      title={t("filters.title")}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" label={t("common.cancel")} onPress={onClose} />
          <Button label={t("filters.apply")} onPress={apply} />
        </>
      }
    >
      <View role="radiogroup" aria-label={t("filters.when")}>
        <Text variant="heading">{t("filters.when")}</Text>
        {([null, ...PERIODS, "chosen"] as const).map((one) => (
          <Choice
            key={one ?? "any"}
            single
            label={t(`filters.${one ?? "any"}`)}
            selected={when === one}
            onPress={() => setWhen(one)}
          />
        ))}
      </View>
      {when === "chosen" && (
        <>
          <Field
            label={t("filters.from")}
            hint={t("filters.dayHint")}
            error={wrong.from}
            value={from}
            onChangeText={setFrom}
            maxLength={10}
          />
          <Field
            label={t("filters.to")}
            hint={t("filters.dayHint")}
            error={wrong.to}
            value={to}
            onChangeText={setTo}
            maxLength={10}
          />
        </>
      )}
      {error && !data && (
        <ErrorNotice title={t("filters.failed")} error={error} onRetry={() => void mutate()} />
      )}
      {data && (
        <View role="group" aria-label={t("filters.status")}>
          <Text variant="heading">{t("filters.status")}</Text>
          {data.states.map(({ code, label }) => (
            <Choice
              key={code}
              label={label}
              selected={status.includes(code)}
              onPress={() => setStatus(toggle(status, code))}
            />
          ))}
        </View>
      )}
      {data && data.channels.length > 0 && (
        <View role="group" aria-label={t("filters.channel")}>
          <Text variant="heading">{t("filters.channel")}</Text>
          {data.channels.map((code) => (
            <Choice
              key={code}
              label={channelName(code)}
              selected={channel.includes(code)}
              onPress={() => setChannel(toggle(channel, code))}
            />
          ))}
        </View>
      )}
    </Dialog>
  );
}
