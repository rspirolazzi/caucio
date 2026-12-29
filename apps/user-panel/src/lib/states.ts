import type { components } from "./api/schema";

export type StateFlow = components["schemas"]["StateFlow"];
export type FlowState = components["schemas"]["FlowState"];
export type StateChange = components["schemas"]["StateChange"];

const CLOSURES = ["CANCELLED", "FAILED"];

/** The way of an order that goes well. The other two can come at any moment. */
export const stepsOf = ({ states }: StateFlow) => states.filter(({ code }) => !CLOSURES.includes(code));

/** The new state goes after one of these. */
export const canBeFollowed = ({ is_terminal }: FlowState) => !is_terminal;

/** Every order starts in the first one. */
export const canBeReplaced = ({ kind, code }: FlowState) => kind === "canonical" && code !== "CREATED";

/** What the change puts in and takes out of the flow. */
export function compareFlows(before: StateFlow, after: StateFlow) {
  const missing = (from: StateFlow, to: StateFlow) =>
    from.states.filter(({ code }) => !to.states.some((state) => state.code === code));
  return { added: missing(after, before), removed: missing(before, after) };
}
