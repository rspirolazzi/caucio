import type { components } from "./api/schema";
import type { Tenant } from "./tenants";

export type Channel = components["schemas"]["Channel"];
export type ChannelState = Tenant["channels"][number];
export type ChannelChange = components["schemas"]["ChannelChangeView"];

export const isUnfinished = ({ status }: ChannelChange) =>
  status !== "succeeded" && status !== "cancelled";

/** One query of the API reads up to this many deliveries. */
export const MAX_PENDING = 1000;
