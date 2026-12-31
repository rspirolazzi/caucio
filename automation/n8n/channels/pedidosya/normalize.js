// Translates a notice of PedidosYa, which always has the whole order. The body is copied into the
// workflow, so it cannot import nor export anything. https://developer.pedidosya.com/api-specifications
function normalize(notice, settings) {
  const DELIVERY = { LOGISTICS_DELIVERY: "channel", VENDOR_DELIVERY: "merchant" };
  // They are no longer in the order.
  const REMOVED = ["NOT_FOUND", "REPLACED"];

  const text = (value) =>
    (typeof value === "string" || typeof value === "number") && String(value).trim() ? String(value).trim() : undefined;
  // What the channel hides is the same as what it does not say.
  const visible = (value) => (text(value)?.includes("*") ? undefined : text(value));
  const amount = (value) => (text(value) !== undefined && Number.isFinite(Number(value)) ? Number(value) : undefined);
  const list = (value) => (Array.isArray(value) ? value : []);
  const join = (separator, ...parts) => parts.filter(Boolean).join(separator) || undefined;
  // Without a time zone nobody knows which moment it is.
  const date = (value) =>
    /T.*(Z|[+-]\d\d:?\d\d)$/.test(text(value) ?? "") && !Number.isNaN(Date.parse(value)) ? text(value) : undefined;
  // Without what is not known. Undefined if there is nothing left.
  const known = (data) => {
    const entries = Object.entries(data).filter(([, value]) => value !== undefined && (!Array.isArray(value) || value.length));
    return entries.length ? Object.fromEntries(entries) : undefined;
  };

  const orderId = text(notice?.order_id);
  const rawStatus = text(notice?.status);
  if (!orderId || !rawStatus) return { valid: false, reason: "Missing order_id or status" };
  const store = notice.client ?? {};
  if (!settings.store_id || text(store.store_id) !== settings.store_id || text(store.chain_id) !== settings.chain_id) {
    return { valid: false, foreign_store: true, reason: "The order is of another store" };
  }
  const status = Object.hasOwn(settings.status_map, rawStatus) ? settings.status_map[rawStatus] : null;
  const createdAt = date(notice.sys?.created_at);
  const promisedFor = date(notice.promised_for);

  const items = list(notice.items)
    .filter((item) => !REMOVED.includes(item.status))
    .map((item, position) => {
      const pricing = item.pricing ?? {};
      const quantity = amount(pricing.quantity) ?? 1;
      // Sold by weight: Medusa only counts whole units, so it is one with its price.
      const whole = Number.isInteger(quantity);
      return {
        external_item_id: text(item._id) ?? text(item.sku) ?? String(position),
        sku: text(item.sku),
        title: text(item.name) ?? text(item.sku) ?? "",
        quantity: whole ? quantity : 1,
        unit_price: whole ? amount(pricing.unit_price) : amount(pricing.total_price),
        options: known({ cantidad: whole ? undefined : String(quantity), comentario: text(item.instructions) }),
        // PedidosYa asks for them back in every change of state.
        channel_item: known({ _id: text(item._id), sku: text(item.sku), pricing: item.original_pricing ?? item.pricing }),
      };
    });

  const buyer = notice.customer ?? {};
  const place = buyer.delivery_address ?? {};
  const customer = known({
    name: join(" ", visible(buyer.first_name), visible(buyer.last_name)),
    phone: visible(buyer.phone_number),
    address: known(Object.fromEntries(Object.entries(place).map(([name, value]) => [name, visible(value)]))),
  });

  const payment = notice.payment ?? {};
  const collect = amount(payment.collect_at_pickup);
  const charge = (name, value) => (amount(value) ? [{ name, amount: Math.abs(amount(value)) }] : []);
  const discounts = list(payment.discounts).flatMap((discount) => charge(text(discount.name) ?? "", discount.value));
  const minutes = createdAt && promisedFor ? Math.round((Date.parse(promisedFor) - Date.parse(createdAt)) / 60000) : 0;
  const cancelled = status === "CANCELLED" ? (notice.cancellation ?? {}) : {};
  return {
    valid: true,
    order: {
      event_id: join(":", "pedidosya", orderId, rawStatus, text(notice.sys?.updated_at)),
      channel: settings.channel,
      external_order_id: orderId,
      status,
      raw_status: rawStatus,
      mapping_missing: status === null,
      mapping_version: settings.mapping_version,
      channel_contract: settings.mapping_version,
      partial: false,
      customer,
      items,
      total: amount(payment.order_total),
      currency: settings.currency || undefined,
      created_at: createdAt,
      updated_at: date(notice.sys?.updated_at),
      respond_by:
        createdAt && settings.answer_minutes > 0
          ? new Date(Date.parse(createdAt) + settings.answer_minutes * 60000).toISOString()
          : undefined,
      fulfilment: known({
        pickup_code: text(notice.order_code),
        delivery_by:
          notice.order_type === "PICKUP"
            ? "customer"
            : Object.hasOwn(DELIVERY, notice.transport_type)
              ? DELIVERY[notice.transport_type]
              : undefined,
        scheduled_for: notice.isPreorder === true ? promisedFor : undefined,
        comments: text(notice.comment),
        collect_amount: collect > 0 ? collect : undefined,
        discounts: discounts.length ? discounts : charge("discount", payment.discount),
        charges: [
          ...charge("shipping", payment.delivery_fee),
          ...charge("service_fee", payment.service_fee),
          ...charge("container", payment.container_charge),
        ],
        minutes: minutes > 0 ? { suggested: minutes } : undefined,
        cancelled_by: text(cancelled.cancelled_by),
        cancel_reason: text(cancelled.reason),
      }),
    },
  };
}
