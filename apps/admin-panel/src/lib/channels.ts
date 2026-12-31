import type { components } from "./api/schema";
import type { Tenant } from "./tenants";

export type Channel = components["schemas"]["Channel"];
export type ChannelState = Tenant["channels"][number];
export type ChannelChange = components["schemas"]["ChannelChangeView"];

export type Connection = components["schemas"]["ConnectionView"];

const REAL_CHANNELS = ["rappi", "pedidosya"] as const;
export type RealChannel = (typeof REAL_CHANNELS)[number];
/** The rest only have the test format. */
export const canConnect = (channel: Channel) =>
  (REAL_CHANNELS as readonly Channel[]).includes(channel);

export const hasRejectedKeys = ({ connection }: Pick<ChannelState, "connection">) =>
  connection?.status === "credentials_rejected";

export const isUnfinished = ({ status }: ChannelChange) =>
  status !== "succeeded" && status !== "cancelled";

/** One query of the API reads up to this many deliveries. */
export const MAX_PENDING = 1000;
