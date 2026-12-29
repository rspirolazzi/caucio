import type { ReactElement, Ref } from "react";
import { ActivityIndicator, FlatList, StyleSheet, View } from "react-native";
import { t } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { ErrorNotice } from "./notice";
import { Text } from "./text";
import { colors } from "./theme";

type ResourceListProps<Item> = {
  /** Undefined until the first answer. */
  items: Item[] | undefined;
  error: ApiError | undefined;
  renderItem: (item: Item) => ReactElement;
  /** What it says without items. */
  empty: string;
  /** What it says if the items could not be loaded. */
  failure: string;
  onRetry: () => void;
  /** Near the end of the list. */
  onMore?: () => void;
  onScroll?: (offset: number) => void;
  /** After the last item. */
  footer?: ReactElement;
  listRef?: Ref<FlatList<Item>>;
  label: string;
};

/** A failure is never shown as an empty list, and what was already loaded stays. */
export function ResourceList<Item extends { id: string }>({
  items,
  error,
  renderItem,
  empty,
  failure,
  onRetry,
  onMore,
  onScroll,
  footer,
  listRef,
  label,
}: ResourceListProps<Item>) {
  if (!items && error) return <ErrorNotice title={failure} error={error} onRetry={onRetry} />;
  if (!items) {
    return (
      <View style={styles.message} role="status">
        <ActivityIndicator color={colors.primary} aria-hidden />
        <Text>{t("common.loading")}</Text>
      </View>
    );
  }
  return (
    <FlatList
      ref={listRef}
      // A list without items is not valid for a screen reader.
      role={items.length ? "list" : undefined}
      aria-label={items.length ? label : undefined}
      data={items}
      keyExtractor={(item) => item.id}
      renderItem={({ item }) => <View role="listitem">{renderItem(item)}</View>}
      ListEmptyComponent={<Text style={styles.message}>{empty}</Text>}
      ListFooterComponent={footer}
      // The rows are light, and by tens they appear late for who goes down quickly.
      maxToRenderPerBatch={50}
      onEndReached={onMore}
      onScroll={onScroll && ((event) => onScroll(event.nativeEvent.contentOffset.y))}
      scrollEventThrottle={100}
    />
  );
}

const styles = StyleSheet.create({
  message: { padding: 24, gap: 12, alignItems: "center", textAlign: "center" },
});
