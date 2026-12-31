import { NOT_CONNECTED } from "./gateway-client"

// Apart from the rest, which need each other: these are read while the modules load.

export const LIVE = `status IN ('pending', 'sending')`

/** `o` is an order that is decided with its channel. */
export const CONNECTED = `(o.channel_contract IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM channel_action lost
   WHERE lost.order_id = o.id AND lost.status = 'failed' AND lost.error_code = '${NOT_CONNECTED}'))`

/** `o` has a decision on its way. */
export const DECIDING = `EXISTS (
  SELECT 1 FROM channel_action live
   WHERE live.order_id = o.id AND live.kind IN ('accept', 'reject', 'cancel') AND live.${LIVE})`
