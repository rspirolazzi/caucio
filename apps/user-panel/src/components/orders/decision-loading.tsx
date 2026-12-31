import { ActivityIndicator, View } from "react-native";
import { Button } from "@/components/button";
import { Dialog } from "@/components/dialog";
import { ErrorNotice } from "@/components/notice";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import type { OrderDetail } from "@/lib/orders";

type DecisionLoadingProps = {
  title: string;
  /** Already loaded, if it does not admit the decision any more. */
  order: OrderDetail | undefined;
  error: ApiError | undefined;
  onRetry: () => void;
  onClose: () => void;
};

/** While there is nothing to decide: the order is on its way, or somebody answered it first. */
export function DecisionLoading({ title, order, error, onRetry, onClose }: DecisionLoadingProps) {
  const author = order?.channel_action?.author;
  return (
    <Dialog
      title={title}
      onClose={onClose}
      actions={<Button variant="secondary" label={t("actions.keep")} onPress={onClose} />}
    >
      {order ? (
        <View role="status">
          <Text variant="strong">{t("answer.gone")}</Text>
          <Text>
            {author
              ? t("answer.goneBy", { author, status: order.status.label })
              : t("answer.goneStatus", { status: order.status.label })}
          </Text>
        </View>
      ) : error ? (
        <ErrorNotice title={t("order.failed")} error={error} onRetry={onRetry} />
      ) : (
        <View role="status">
          <ActivityIndicator color={colors.primary} aria-hidden />
          <Text>{t("common.loading")}</Text>
        </View>
      )}
    </Dialog>
  );
}
