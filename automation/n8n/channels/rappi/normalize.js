// Translates a notice of Rappi, as channel-gateway sends it. The body is copied into the workflow, so
// it cannot import nor export anything. https://dev-portal.dev.rappi.com/api/
function normalize(notice, settings) {
  // They happen in the normal flow and say nothing about the state.
  const WITHOUT_EFFECT = ["replace_storekeeper", "domiciliary_in_store", "arrive"];
  const DELIVERY = { delivery: "channel", marketplace: "merchant", pickup: "customer" };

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

  const payload = notice?.payload ?? {};
  const event = text(notice?.event);
  const isOrder = event === "new_order";
  const detail = (isOrder ? payload.order_detail : payload) ?? {};
  const orderId = text(detail.order_id);
  if (!text(notice?.event_id) || !event || !orderId) {
    return { valid: false, reason: "Missing event_id, event or order_id" };
  }
  const status = Object.hasOwn(settings.status_map, event) ? settings.status_map[event] : null;
  const order = {
    event_id: text(notice.event_id),
    channel: settings.channel,
    external_order_id: orderId,
    status,
    raw_status: event,
    mapping_missing: status === null && !WITHOUT_EFFECT.includes(event),
    mapping_version: settings.mapping_version,
    channel_contract: settings.mapping_version,
    updated_at: date(notice.sent_at),
  };
  if (!isOrder) {
    const fulfilment = status === "CANCELLED" ? { cancel_reason: event } : undefined;
    return { valid: true, order: { ...order, partial: true, fulfilment } };
  }

  const items = list(detail.items).map((item, position) => {
    const options = list(item.subitems);
    // The price of Rappi leaves out the options, and their total does not.
    const extra = options.reduce((sum, option) => sum + (amount(option.price) ?? 0) * (amount(option.quantity) ?? 1), 0);
    const price = amount(item.price);
    return {
      external_item_id: text(item.id) ?? text(item.sku) ?? String(position),
      sku: text(item.sku),
      title: text(item.name) ?? text(item.sku) ?? "",
      quantity: amount(item.quantity) ?? 1,
      unit_price: price === undefined ? undefined : Number((price + extra).toFixed(2)),
      options: known({
        opciones: options
          .map((option) => join(" × ", amount(option.quantity) > 1 && String(option.quantity), text(option.name)))
          .filter(Boolean),
        // Their reference says that it is a list, and their example has a text.
        comentario: join(", ", ...[item.comments].flat().map(text)),
      }),
    };
  });

  const buyer = payload.customer ?? {};
  const place = detail.delivery_information ?? {};
  const street = join(" ", visible(place.street_name), visible(place.street_number));
  const customer = known({
    name: join(" ", visible(buyer.first_name), visible(buyer.last_name)),
    phone: visible(buyer.phone_number),
    address: known({
      line1: street ?? visible(place.complete_address),
      line2: join(", ", visible(place.complement), visible(place.neighborhood)),
      city: visible(place.city),
      postal_code: visible(place.postal_code),
    }),
  });

  const totals = detail.totals ?? {};
  const collect = amount(totals.total_to_pay);
  const charge = (name, value) => (amount(value) ? [{ name, amount: amount(value) }] : []);
  const answerBy = date(notice.sent_at) && settings.answer_minutes > 0;
  return {
    valid: true,
    order: {
      ...order,
      partial: false,
      customer,
      items,
      total: amount(totals.total_order),
      currency: settings.currency || undefined,
      created_at: date(detail.created_at) ?? date(notice.sent_at),
      respond_by: answerBy
        ? new Date(Date.parse(notice.sent_at) + settings.answer_minutes * 60000).toISOString()
        : undefined,
      fulfilment: known({
        delivery_by: Object.hasOwn(DELIVERY, detail.delivery_method) ? DELIVERY[detail.delivery_method] : undefined,
        collect_amount: collect > 0 ? collect : undefined,
        discounts: list(detail.discounts).flatMap((discount) =>
          charge(text(discount.title) ?? text(discount.description) ?? "", discount.value)
        ),
        charges: [
          ...charge("shipping", totals.charges?.shipping),
          ...charge("service_fee", totals.charges?.service_fee),
          ...charge("tip", totals.other_totals?.tip),
        ],
        minutes: known({
          suggested: amount(detail.cooking_time),
          min: amount(detail.min_cooking_time),
          max: amount(detail.max_cooking_time),
        }),
      }),
    },
  };
}
