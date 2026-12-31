/**
 * The web application and an API in memory, with the types of the contract.
 *
 * Each test creates its merchant with `POST /test/merchants`, so they can run at the same time.
 * Here a rule of the API is only as real as the screens need: `apps/admin-api/tests` has them.
 */
import { createHash, randomUUID } from "node:crypto";
import { existsSync, readFileSync, statSync } from "node:fs";
import { createServer, type IncomingMessage } from "node:http";
import path from "node:path";
import type { components } from "../src/lib/api/schema.d.ts";

type Schemas = components["schemas"];
export type Person = Schemas["Me"] & { password: string };
export type Order = Schemas["OrderDetail"];
export type Merchant = {
  slug: string;
  suspended: boolean;
  /** Its server does not answer, as during a cut. */
  down: boolean;
  people: Person[];
  /** Token of each session, with the id of its person. */
  sessions: Record<string, string>;
  orders: Order[];
  /** Every read of its orders fails. */
  broken: boolean;
  /** The next change of state is applied, but its answer never arrives. */
  cutAnswers: number;
  /** The key of each change that was applied, and every one that was received. */
  applied: string[];
  received: Schemas["TransitionRequest"][];
  /** What the persons decided with the channel, and how the channel answers. `hold` never does. */
  decisions: Schemas["ChannelDecision"][];
  channelAnswer: "hold" | "confirm" | "not_needed" | "fail" | "refuse";
  /** Of each person, from the newest to the oldest. */
  notices: Record<string, Schemas["Notice"][]>;
  preferences: Record<string, Schemas["Preferences"]>;
  /** Of the ones in `people` who cannot enter any more, since when. */
  revoked: Record<string, string>;
  channels: Record<string, Schemas["Channel"]>;
  /** What was received, to compare it with what was written. */
  credentials: Record<string, Schemas["Credentials"]>;
  testResult: Pick<Schemas["TestResult"], "status" | "reason">;
  /** From the newest to the oldest. */
  deliveries: Schemas["BuyerDelivery"][];
  /** How many links each order had, and if the last one works. */
  links: Record<string, { version: number; active: boolean }>;
  flow: Schemas["StateFlow"];
  /** The requests that already changed the flow. */
  flowRequests: string[];
};

type Call = {
  merchant: Merchant;
  me: Person;
  token: string;
  params: Record<string, string>;
  query: URLSearchParams;
  /** What the header of a search says. */
  search: string;
  body: any;
};
type Answer = { status: number; body?: unknown; headers?: Record<string, string>; cut?: boolean };
type Operation = { role: Schemas["Role"] | "any"; run: (call: Call) => Answer };

const ROOT = path.resolve(import.meta.dirname, "..", "dist", "web");
const PORT = Number(process.env.PORT ?? 3200);
const COOKIE = "caucio_panel_session";
const ROLES = ["read", "write", "admin"];

const merchants = new Map<string, Merchant>();

const ok = (body: unknown): Answer => ({ status: 200, body });
const done: Answer = { status: 204 };
const fail = (status: number, code: string): Answer => ({ status, body: { code, message: code } });

const meOf = ({ password: _, ...me }: Person): Schemas["Me"] => me;
const cookieOf = (merchant: Merchant, token: string) =>
  `${COOKIE}=${token}; Path=/api/${merchant.slug}; HttpOnly; SameSite=Strict${token ? "" : "; Max-Age=0"}`;

function closeSessions(merchant: Merchant, me: Person, except?: string) {
  for (const [token, id] of Object.entries(merchant.sessions)) {
    if (id === me.id && token !== except) delete merchant.sessions[token];
  }
}

const summaryOf = ({
  id, reference, channel, status, customer_name, total, currency, created_at, needs_review, respond_by,
  scheduled_for, can_answer, channel_action,
}: Order): Schemas["OrderSummary"] => ({
  id, reference, channel, status, customer_name, total, currency, created_at, needs_review, respond_by,
  scheduled_for, can_answer, channel_action,
});

/** What the person sees of it. Who can only read decides nothing. */
function viewOf(order: Order, me: Person): Order {
  if (me.role !== "read") return { ...order, next_states: nextStates(order, me) };
  const channel_action = order.channel_action && { ...order.channel_action, can_retry: false };
  return { ...order, next_states: [], can_answer: false, channel_options: null, channel_action };
}

const NOTHING = { accept: null, reject: null, cancel: null };
/** So that a person can see that it is on its way. */
const ANSWER_MS = 1200;

/** The channel answers what was sent some time ago. */
function answerOrders({ orders, channelAnswer }: Merchant) {
  for (const order of orders) {
    const action = order.channel_action;
    if (action?.status !== "sending" || channelAnswer === "hold") continue;
    if (Date.now() - Date.parse(action.created_at) < ANSWER_MS) continue;
    const ended = { ...action, finished_at: new Date().toISOString() };
    if (channelAnswer === "fail") {
      order.channel_action = { ...ended, status: "failed", error_code: "CHANNEL_UNAVAILABLE", can_retry: true };
      continue;
    }
    const refused = channelAnswer === "refuse";
    order.channel_action = refused
      ? { ...ended, status: "refused", error_code: "CHANNEL_ORDER_CHANGED" }
      : { ...ended, status: "confirmed", notified: channelAnswer === "confirm" };
    // The order had already changed, or the channel does not let it.
    if (action.kind === "ready" || (refused && action.kind === "cancel")) continue;
    if (action.kind === "cancel" || action.kind === "reject") {
      order.history.push({
        from: order.status, to: { code: "CANCELLED", label: "Cancelado" }, author: action.author,
        source: "panel", occurred_at: ended.finished_at,
      });
    }
    order.status = refused || action.kind !== "accept"
      ? { code: "CANCELLED", label: "Cancelado" }
      : { code: "IN_PREPARATION", label: "En preparación" };
    order.respond_by = null;
  }
}

function decide({ merchant, me, params, body }: Call): Answer {
  const order = merchant.orders.find(({ id }) => id === params.order_id);
  if (!order) return fail(404, "ORDER_NOT_FOUND");
  const { kind, idempotency_key, minutes = null, reason = null } = body as Schemas["ChannelDecision"];
  if (!merchant.applied.includes(idempotency_key)) {
    if (kind === "cancel" ? !order.channel_options?.cancel : !order.can_answer) {
      return fail(409, "CHANNEL_ACTION_PENDING");
    }
    if (order.respond_by && Date.parse(order.respond_by) <= Date.now()) return fail(410, "ORDER_EXPIRED");
    merchant.applied.push(idempotency_key);
    merchant.decisions.push(body);
    order.can_answer = false;
    order.channel_options = NOTHING;
    order.channel_action = {
      id: randomUUID(), kind, status: "sending", notified: false, minutes, reason, author: me.email,
      error_code: null, created_at: new Date().toISOString(), finished_at: null, can_retry: false,
    };
  }
  return { status: 202, body: viewOf(order, me) };
}

function retryDecision({ merchant, me, params }: Call): Answer {
  const order = merchant.orders.find(({ id }) => id === params.order_id);
  const action = order?.channel_action;
  if (!order || action?.id !== params.action_id) return fail(404, "CHANNEL_ACTION_NOT_FOUND");
  if (!action?.can_retry) return fail(409, "CHANNEL_ACTION_NOT_ALLOWED");
  const created_at = new Date().toISOString();
  order.channel_action = { ...action, status: "sending", can_retry: false, error_code: null, created_at };
  return { status: 202, body: viewOf(order, me) };
}

function listOrders({ merchant, me, query, search }: Call): Answer {
  if (merchant.broken) return fail(500, "INTERNAL_ERROR");
  const [states, channels] = [query.getAll("status"), query.getAll("channel")];
  const [from, to, cursor] = [query.get("from"), query.get("to"), query.get("cursor")];
  const text = search.toLowerCase();
  const limit = Number(query.get("limit") ?? 50);
  // The position is the date and the id, as in the real one.
  const place = (order: Order) => `${order.created_at} ${order.id}`;
  const found = merchant.orders
    .filter((order) => !states.length || states.includes(order.status.code))
    .filter((order) => !channels.length || channels.includes(order.channel ?? ""))
    .filter((order) => (!from || order.created_at >= from) && (!to || order.created_at < to))
    .filter((order) => `${order.reference} ${order.customer_name}`.toLowerCase().includes(text))
    .filter((order) => !cursor || place(order) < cursor)
    .sort((one, other) => (place(one) < place(other) ? 1 : -1));
  const items = found.slice(0, limit);
  const last = items.at(-1);
  const page: Schemas["OrderPage"] = {
    items: items.map((order) => summaryOf(viewOf(order, me))),
    next_cursor: last && found.length > items.length ? place(last) : null,
  };
  return ok(page);
}

/** From the orders, as the real one. Who has no id is not a customer. */
function customersOf(orders: Order[]): Schemas["CustomerDetail"][] {
  const found = new Map<string, Schemas["CustomerDetail"]>();
  const newest = [...orders].sort((one, other) => (one.created_at < other.created_at ? 1 : -1));
  for (const order of newest) {
    const { id, name, email, phone } = order.customer ?? { id: null };
    if (!id) continue;
    const { channel, created_at } = order;
    const customer = found.get(id) ?? {
      id, name: name ?? null, email: email ?? null, phone: phone ?? null, channel,
      order_count: 0, last_order_at: created_at, orders: [],
    };
    customer.order_count += 1;
    if (customer.orders.length < 50) customer.orders.push(summaryOf(order));
    found.set(id, customer);
  }
  return [...found.values()];
}

function listCustomers({ merchant, query, search }: Call): Answer {
  if (merchant.broken) return fail(500, "INTERNAL_ERROR");
  const text = search.toLowerCase();
  const limit = Number(query.get("limit") ?? 50);
  const start = Number(query.get("cursor") ?? 0);
  const found = customersOf(merchant.orders)
    .filter(({ name, email, phone }) => `${name} ${email} ${phone}`.toLowerCase().includes(text))
    .map(({ orders: _, ...customer }) => customer);
  const next = start + limit;
  return ok({ items: found.slice(start, next), next_cursor: next < found.length ? String(next) : null });
}

/** The base flow. Every step of it can also close the order. */
const FLOW = [
  ["CREATED", "Creado"], ["IN_PREPARATION", "En preparación"], ["READY", "Listo"],
  ["IN_TRANSIT", "En camino"], ["DELIVERED", "Entregado"],
].map(([code = "", label = ""]) => ({ code, label }));
const CLOSURES = [{ code: "CANCELLED", label: "Cancelado" }, { code: "FAILED", label: "Fallido" }];

const stateOf = (code: string, label: string, replaces: string | null = null): Schemas["FlowState"] => ({
  code, label, replaces,
  kind: code.startsWith("CUSTOM_") ? "custom" : "canonical",
  is_terminal: ["DELIVERED", "CANCELLED", "FAILED"].includes(code),
});

/** How the flow would be, or the reason to reject it. */
function changeFlow({ merchant: { flow }, body }: Call): Schemas["StateFlow"] | Answer {
  const { base_version, change } = body as Schemas["StateFlowPreview"];
  if (base_version !== flow.version) return fail(409, "STATE_CATALOG_VERSION_CONFLICT");
  const states = [...flow.states];
  const place = (code: string) => states.findIndex((state) => state.code === code);
  if (change.action === "remove") {
    const original = FLOW.find(({ label }) => label === states[place(change.code)]?.replaces);
    states.splice(place(change.code), 1, ...(original ? [stateOf(original.code, original.label)] : []));
    return { version: flow.version, states };
  }
  const replaced = change.action === "replace" ? states[place(change.replaces)] : undefined;
  const index = change.action === "replace" ? place(change.replaces) : place(change.after) + 1;
  states.splice(index, replaced ? 1 : 0, stateOf(`CUSTOM_${flow.version}`, change.label, replaced?.label));
  if (states.filter(({ label }) => label === change.label).length > 1) return fail(409, "STATE_KEY_CONFLICT");
  return { version: flow.version, states };
}

function saveFlow(call: Call): Answer {
  const { merchant, body } = call;
  if (!merchant.flowRequests.includes(body.request_id)) {
    const changed = changeFlow(call);
    if ("status" in changed) return changed;
    merchant.flow = { ...changed, version: changed.version + 1 };
    merchant.flowRequests.push(body.request_id);
  }
  return { status: 201, body: merchant.flow };
}

function nextStates(order: Order, me: Person): Order["next_states"] {
  // A real channel decides how to leave the first one, and what is cancelled.
  const connected = order.channel_options !== null;
  const { kind, status } = order.channel_action ?? {};
  const deciding = status === "sending" && kind !== "ready";
  if (connected && (deciding || order.status.code === "CREATED")) return [];
  const next = FLOW[FLOW.findIndex(({ code }) => code === order.status.code) + 1];
  const open = FLOW.some(({ code }) => code === order.status.code) && next;
  if (!open || me.role === "read") return [];
  return [next, ...CLOSURES.filter(({ code }) => !connected || code !== "CANCELLED")];
}

function changeOrder({ merchant, me, params, body }: Call): Answer {
  const order = merchant.orders.find(({ id }) => id === params.order_id);
  if (!order) return fail(404, "ORDER_NOT_FOUND");
  const sent = body as Schemas["TransitionRequest"];
  merchant.received.push(sent);
  if (!merchant.applied.includes(sent.idempotency_key)) {
    if (sent.from_status !== order.status.code) return fail(409, "ORDER_CHANGED");
    const to = nextStates(order, me).find(({ code }) => code === sent.to_status);
    if (!to) return fail(422, "INVALID_STATE_TRANSITION");
    merchant.applied.push(sent.idempotency_key);
    const occurred_at = new Date().toISOString();
    order.history.push({ from: order.status, to, author: me.email, source: "panel", occurred_at });
    order.status = to;
    if (order.channel_options && to.code === "READY") {
      order.channel_action = {
        id: randomUUID(), kind: "ready", status: "sending", notified: false, minutes: null, reason: null,
        author: me.email, error_code: null, created_at: occurred_at, finished_at: null, can_retry: false,
      };
    }
  }
  const cut = merchant.cutAnswers > 0;
  if (cut) merchant.cutAnswers -= 1;
  return { ...ok({ ...order, next_states: nextStates(order, me) }), cut };
}

const unreadOf = (notices: Schemas["Notice"][]) => notices.filter(({ read }) => !read).length;

function listNotices({ merchant, me, query }: Call): Answer {
  const notices = merchant.notices[me.id] ?? [];
  const limit = Number(query.get("limit") ?? 50);
  const start = notices.findIndex(({ id }) => id === query.get("cursor")) + 1;
  const items = notices.slice(start, start + limit);
  const page: Schemas["NoticePage"] = {
    items,
    next_cursor: notices.length > start + limit ? (items.at(-1)?.id ?? null) : null,
    unread: unreadOf(notices),
  };
  return ok(page);
}

function readNotices({ merchant, me, body }: Call): Answer {
  const notices = merchant.notices[me.id] ?? [];
  const sent = body as Schemas["NoticesRead"];
  const start = "up_to" in sent ? notices.findIndex(({ id }) => id === sent.up_to) : -1;
  notices.forEach((notice, index) => {
    if ("ids" in sent ? sent.ids.includes(notice.id) : start >= 0 && index >= start) notice.read = true;
  });
  return ok({ unread: unreadOf(notices) });
}

const LIMIT = 3;

const userOf = ({ revoked }: Merchant, person: Person): Schemas["User"] => ({
  id: person.id,
  email: person.email,
  role: person.role,
  status: revoked[person.id] ? "revoked" : person.must_change_password ? "pending" : "active",
  password_expires_at: person.must_change_password
    ? new Date(Date.now() + 7 * 24 * 3600_000).toISOString()
    : null,
  created_at: "2026-05-10T12:00:00.000Z",
  revoked_at: revoked[person.id] ?? null,
});

function issue(merchant: Merchant, person: Person): Schemas["UserWithPassword"] {
  person.password = `temporal-${randomUUID().slice(0, 7)}`;
  person.must_change_password = true;
  closeSessions(merchant, person);
  return { user: userOf(merchant, person), temporary_password: person.password };
}

function addUser({ merchant, body }: Call): Answer {
  const { email, role } = body as Schemas["UserCreate"];
  const { people, revoked } = merchant;
  const known = people.find((person) => person.email === email);
  if (known && !revoked[known.id]) return fail(409, "USER_ALREADY_EXISTS");
  if (people.filter(({ id }) => !revoked[id]).length >= LIMIT) return fail(409, "MAX_USERS_REACHED");
  const merchant_name = people[0]?.merchant_name ?? "";
  const person = known ?? {
    id: randomUUID(), email, role, must_change_password: true, merchant_name, password: "",
  };
  if (!known) people.push(person);
  delete revoked[person.id];
  person.role = role;
  return { status: 201, body: issue(merchant, person) };
}

/** Finds who is changed, unless that leaves the merchant without an administrator. */
function changeUser({ merchant, params }: Call, removes: (person: Person) => boolean, change: (person: Person) => Answer) {
  const { people, revoked } = merchant;
  const person = people.find(({ id }) => id === params.user_id && !revoked[id]);
  if (!person) return fail(404, "PANEL_USER_NOT_FOUND");
  const others = people.some(
    (other) => other !== person && other.role === "admin" && !revoked[other.id] && !other.must_change_password,
  );
  if (person.role === "admin" && removes(person) && !others) return fail(409, "LAST_ADMIN");
  return change(person);
}

const channelOf = ({ channels }: Merchant, channel: string): Schemas["Channel"] =>
  channels[channel] ?? {
    channel: channel as Schemas["Channel"]["channel"],
    is_configured: false, is_enabled: false, sender: null, updated_at: null,
  };

function saveChannel({ merchant, params, body }: Call): Answer {
  const { channel = "" } = params;
  const before = channelOf(merchant, channel);
  merchant.credentials[channel] = body;
  merchant.channels[channel] = {
    ...before,
    is_configured: true,
    is_enabled: before.is_enabled || !before.is_configured,
    sender: body.from_email ?? body.from_number ?? null,
    updated_at: new Date().toISOString(),
  };
  return ok(merchant.channels[channel]);
}

function listDeliveries({ merchant, query, search }: Call): Answer {
  const [order, states] = [query.get("order_id"), query.getAll("status")];
  const limit = Number(query.get("limit") ?? 50);
  const found = merchant.deliveries.filter(
    ({ order_id, status }) => (!order || order_id === order) && (!states.length || states.includes(status)),
  );
  return ok({ items: found.slice(0, limit), next_cursor: found.length > limit ? "more" : null });
}

function shareOrder({ merchant, params: { order_id: id = "" } }: Call): Answer {
  if (!merchant.orders.some((order) => order.id === id)) return fail(404, "ORDER_NOT_FOUND");
  const link = merchant.links[id];
  const version = link?.active ? link.version : (link?.version ?? 0) + 1;
  merchant.links[id] = { version, active: true };
  return ok({ url: `http://track.localhost/${merchant.slug}#${id}.${version}`, expires_at: null });
}

/** Each story adds its own. */
const OPERATIONS: Record<string, Operation> = {
  "DELETE /session": {
    role: "any",
    run: ({ merchant, token }) => {
      delete merchant.sessions[token];
      return { ...done, headers: { "Set-Cookie": cookieOf(merchant, "") } };
    },
  },
  "DELETE /sessions": {
    role: "any",
    run: ({ merchant, me }) => {
      closeSessions(merchant, me);
      return { ...done, headers: { "Set-Cookie": cookieOf(merchant, "") } };
    },
  },
  "PUT /me/password": {
    role: "any",
    run: ({ merchant, me, token, body }) => {
      const change = body as Schemas["PasswordChange"];
      if (change.current_password !== me.password) return fail(401, "INVALID_CREDENTIALS");
      me.password = change.new_password;
      me.must_change_password = false;
      closeSessions(merchant, me, token);
      return done;
    },
  },
  "GET /orders": { role: "read", run: listOrders },
  "GET /orders/filters": {
    role: "read",
    run: ({ merchant: { orders } }) => {
      const states = new Map(orders.map(({ status }) => [status.code, status]));
      const filters: Schemas["OrderFilters"] = {
        channels: [...new Set(orders.flatMap(({ channel }) => channel ?? []))].sort(),
        states: [...states.values()],
      };
      return ok(filters);
    },
  },
  "GET /orders/{order_id}": {
    role: "read",
    run: ({ merchant, me, params }) => {
      const order = merchant.orders.find(({ id }) => id === params.order_id);
      if (!order) return fail(404, "ORDER_NOT_FOUND");
      return ok(viewOf(order, me));
    },
  },
  "POST /orders/{order_id}/channel-actions": { role: "write", run: decide },
  "POST /orders/{order_id}/channel-actions/{action_id}/retry": { role: "write", run: retryDecision },
  "POST /orders/{order_id}/transitions": { role: "write", run: changeOrder },
  "GET /notices": { role: "write", run: listNotices },
  "POST /notices/read": { role: "write", run: readNotices },
  "GET /me/preferences": {
    role: "write",
    run: ({ merchant, me }) =>
      ok(merchant.preferences[me.id] ?? { email_enabled: false, sound_enabled: false }),
  },
  "PUT /me/preferences": {
    role: "write",
    run: ({ merchant, me, body }) => {
      merchant.preferences[me.id] = body as Schemas["Preferences"];
      return ok(body);
    },
  },
  "GET /users": {
    role: "admin",
    run: ({ merchant }) =>
      ok({ items: merchant.people.map((person) => userOf(merchant, person)), limit: LIMIT }),
  },
  "POST /users": { role: "admin", run: addUser },
  "PATCH /users/{user_id}": {
    role: "admin",
    run: (call) => {
      const { role, expected_role } = call.body as Schemas["UserRoleChange"];
      return changeUser(call, () => role !== "admin", (person) => {
        if (person.role !== role && person.role !== expected_role) return fail(409, "STALE_DATA");
        person.role = role;
        return ok(userOf(call.merchant, person));
      });
    },
  },
  "DELETE /users/{user_id}": {
    role: "admin",
    run: (call) =>
      changeUser(call, () => true, (person) => {
        call.merchant.revoked[person.id] = new Date().toISOString();
        closeSessions(call.merchant, person);
        return done;
      }),
  },
  "POST /users/{user_id}/temporary-password": {
    role: "admin",
    run: (call) => changeUser(call, () => false, (person) => ok(issue(call.merchant, person))),
  },
  "GET /customers": { role: "read", run: listCustomers },
  "GET /customers/{customer_id}": {
    role: "read",
    run: ({ merchant, params }) => {
      const found = customersOf(merchant.orders).find(({ id }) => id === params.customer_id);
      return found ? ok(found) : fail(404, "CUSTOMER_NOT_FOUND");
    },
  },
  "GET /order-states": { role: "read", run: ({ merchant }) => ok(merchant.flow) },
  "POST /order-states": { role: "admin", run: saveFlow },
  "POST /order-states/preview": {
    role: "admin",
    run: (call) => {
      const changed = changeFlow(call);
      return "status" in changed ? changed : ok(changed);
    },
  },
  "GET /notification-channels": {
    role: "admin",
    run: ({ merchant }) =>
      ok({ items: ["email", "sms", "telegram"].map((channel) => channelOf(merchant, channel)) }),
  },
  "PATCH /notification-channels/{channel}": {
    role: "admin",
    run: ({ merchant, params: { channel = "" }, body }) => {
      const before = channelOf(merchant, channel);
      if (!before.is_configured && body.is_enabled) return fail(422, "CHANNEL_NOT_CONFIGURED");
      merchant.channels[channel] = { ...before, is_enabled: body.is_enabled };
      return ok(merchant.channels[channel]);
    },
  },
  "PUT /notification-channels/{channel}/credentials": { role: "admin", run: saveChannel },
  "DELETE /notification-channels/{channel}/credentials": {
    role: "admin",
    run: ({ merchant, params: { channel = "" } }) => {
      delete merchant.channels[channel];
      return done;
    },
  },
  "POST /notification-channels/{channel}/test-message": {
    role: "admin",
    run: ({ merchant, params: { channel = "" } }) =>
      channelOf(merchant, channel).is_configured
        ? { status: 202, body: { delivery_id: randomUUID(), ...merchant.testResult } }
        : fail(409, "CHANNEL_NOT_CONFIGURED"),
  },
  "GET /deliveries": { role: "admin", run: listDeliveries },
  "POST /orders/{order_id}/tracking-link": { role: "write", run: shareOrder },
  "DELETE /orders/{order_id}/tracking-link": {
    role: "write",
    run: ({ merchant, params: { order_id: id = "" } }) => {
      const link = merchant.links[id];
      if (link) link.active = false;
      return done;
    },
  },
  "GET /me": { role: "any", run: ({ me }) => ok(meOf(me)) },
};

function login(merchant: Merchant | undefined, body: Schemas["LoginRequest"]): Answer {
  const person = merchant?.people.find(({ email }) => email === body.email);
  if (!merchant || !person || merchant.revoked[person.id] || person.password !== body.password) {
    return fail(401, "INVALID_CREDENTIALS");
  }
  if (merchant.suspended) return fail(403, "TENANT_SUSPENDED");
  const token = randomUUID();
  merchant.sessions[token] = person.id;
  const answer: Schemas["Session"] = { me: meOf(person), token: null };
  return { ...ok(answer), headers: { "Set-Cookie": cookieOf(merchant, token) } };
}

function findOperation(method: string, address: string) {
  const parts = address.split("/");
  for (const [name, operation] of Object.entries(OPERATIONS)) {
    const [verb, pattern = ""] = name.split(" ");
    const wanted = pattern.split("/");
    if (verb !== method || wanted.length !== parts.length) continue;
    const params: Record<string, string> = {};
    const matches = wanted.every((part, index) => {
      const value = decodeURIComponent(parts[index] ?? "");
      if (!part.startsWith("{")) return part === value;
      params[part.slice(1, -1)] = value;
      return true;
    });
    if (matches) return { operation, params };
  }
  return null;
}

async function answerApi(request: IncomingMessage, url: URL): Promise<Answer> {
  const [, , slug = "", ...rest] = url.pathname.split("/");
  const address = `/${rest.join("/")}`;
  const method = request.method ?? "GET";
  const merchant = merchants.get(slug);
  const text = await read(request);
  const body = text ? JSON.parse(text) : null;
  if (merchant?.down) return { status: 502 };
  if (method === "POST" && address === "/session") return login(merchant, body);

  const token = new RegExp(`${COOKIE}=([\\w-]+)`).exec(request.headers.cookie ?? "")?.[1] ?? "";
  const me = merchant?.people.find(({ id }) => id === merchant.sessions[token]);
  if (!merchant || !me) return fail(401, "UNAUTHORIZED");
  if (merchant.suspended) return fail(403, "TENANT_SUSPENDED");
  const found = findOperation(method, address);
  if (!found) return fail(404, "NOT_FOUND");
  const { operation, params } = found;
  answerOrders(merchant);
  if (operation.role !== "any") {
    if (me.must_change_password) return fail(403, "PASSWORD_CHANGE_REQUIRED");
    if (ROLES.indexOf(me.role) < ROLES.indexOf(operation.role)) return fail(403, "FORBIDDEN");
  }
  const search = decodeURIComponent(String(request.headers["x-search"] ?? ""));
  return operation.run({ merchant, me, token, params, query: url.searchParams, search, body });
}

/** Lets a test prepare a merchant, and change it while the application is open. */
async function answerTest(request: IncomingMessage, slug: string | undefined): Promise<Answer> {
  const text = await read(request);
  if (request.method === "GET") return ok(merchants.get(slug ?? "") ?? null);
  const changes = JSON.parse(text) as Partial<Merchant>;
  const created: Merchant = {
    slug: slug ?? `comercio-${randomUUID().slice(0, 8)}`,
    suspended: false,
    down: false,
    people: [],
    sessions: {},
    orders: [],
    broken: false,
    cutAnswers: 0,
    applied: [],
    received: [],
    decisions: [],
    channelAnswer: "hold",
    notices: {},
    preferences: {},
    revoked: {},
    channels: {},
    credentials: {},
    testResult: { status: "delivered", reason: null },
    deliveries: [],
    links: {},
    flow: { version: 1, states: [...FLOW, ...CLOSURES].map(({ code, label }) => stateOf(code, label)) },
    flowRequests: [],
  };
  const merchant = { ...created, ...merchants.get(slug ?? ""), ...changes };
  merchants.set(merchant.slug, merchant);
  return ok(merchant);
}

async function read(request: IncomingMessage): Promise<string> {
  const chunks: Buffer[] = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf-8");
}

const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
  ".ttf": "font/ttf", ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json",
  ".mp3": "audio/mpeg",
};
/** The real one, so that the tests find what it blocks. */
const POLICY = /Content-Security-Policy "([^"]+)"/.exec(
  readFileSync(path.join(import.meta.dirname, "..", "nginx.conf"), "utf-8"),
)?.[1];
if (!POLICY) throw new Error("nginx.conf has no Content-Security-Policy");

createServer(async (request, response) => {
  const url = new URL(request.url ?? "/", `http://localhost:${PORT}`);
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/test/")) {
    const { status, body, headers, cut } = url.pathname.startsWith("/api/")
      ? await answerApi(request, url)
      : await answerTest(request, url.pathname.split("/")[3]);
    if (cut) return void request.socket.destroy();
    const text = body === undefined ? "" : JSON.stringify(body);
    const version = `W/"${createHash("sha1").update(text).digest("base64")}"`;
    response.setHeader("Cache-Control", "no-store");
    response.setHeader("X-Correlation-ID", randomUUID());
    for (const [name, value] of Object.entries(headers ?? {})) response.setHeader(name, value);
    // As Express does, also with its exception.
    const isRead = request.method === "GET" && status === 200;
    if (isRead) response.setHeader("ETag", version);
    const fresh =
      isRead &&
      request.headers["if-none-match"] === version &&
      !request.headers["cache-control"]?.includes("no-cache");
    if (text && !fresh) response.setHeader("Content-Type", "application/json");
    response.writeHead(fresh ? 304 : status).end(fresh ? undefined : text);
    return;
  }
  response.setHeader("Content-Security-Policy", POLICY);
  if (url.pathname === "/config.json") {
    response.setHeader("Content-Type", TYPES[".json"] ?? "");
    response.end(JSON.stringify({ support_contact: "soporte@caucio.test" }));
    return;
  }
  const file = path.join(ROOT, decodeURIComponent(url.pathname));
  const exists = file.startsWith(ROOT + path.sep) && existsSync(file) && statSync(file).isFile();
  const served = exists ? file : path.join(ROOT, "index.html");
  response.setHeader("Content-Type", TYPES[path.extname(served)] ?? "application/octet-stream");
  response.end(readFileSync(served));
}).listen(PORT, "127.0.0.1");
