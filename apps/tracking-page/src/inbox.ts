import type { Notification, Novu } from "@novu/js"
import { type InboxSession, type Link, requestInboxSession } from "./api"
import { element, text, time } from "./view"

const SHOWN = 10

export interface Inbox {
  node: HTMLElement
  /** Open it, or do nothing if it already is. A failed one is tried again. */
  open(): Promise<void>
  close(): void
}

interface Listeners {
  /** A notification arrived, so the order changed. */
  onNotice(): void
  onUnavailable(): void
}

type Notice = Pick<Notification, "id" | "body" | "data" | "createdAt">

/** Novu escapes the body as HTML, and leaves the data as it was sent. */
function textOf({ body, data }: Notice): string {
  const sent: unknown = data?.text
  return typeof sent === "string" && sent ? sent : body
}

/** The page works without the inbox, so its failures only leave it hidden. */
export function createInbox(link: Link, { onNotice, onUnavailable }: Listeners): Inbox {
  const node = element("section", "inbox")
  node.hidden = true
  let client: Novu | null = null
  let opening = false
  let closed = false
  let listed = false
  let notices: Notice[] = []
  let run = 0

  async function connect(session: InboxSession): Promise<Novu | null> {
    // Apart from the page, to show the order without waiting for it.
    const { Novu } = await import("@novu/js")
    if (closed) return null
    const socket = new URL(session.socket_url)
    return new Novu({
      applicationIdentifier: session.application_identifier,
      apiUrl: session.api_url,
      socketUrl: socket.origin,
      socketOptions: { socketType: "self-hosted", path: `${socket.pathname}/socket.io` },
      useCache: false,
      initialToken: session.token,
      getToken: async () => {
        const next = await requestInboxSession(link)
        if (next.kind === "ok") return next.value.token
        if (next.kind === "error") throw new Error("The inbox could not be renewed")
        if (next.kind === "unavailable" && !closed) onUnavailable()
        return null
      },
    })
  }

  async function load(): Promise<void> {
    const current = ++run
    const result = await client?.notifications.list({ limit: SHOWN })
    // There is a newer request, or the page moved on.
    if (closed || current !== run || !result?.data) return
    listed = true
    // What arrived while the list was on its way may not be in it.
    show([...notices, ...result.data.notifications])
  }

  function show(next: Notice[]): void {
    notices = [...new Map(next.map((item) => [item.id, item])).values()]
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
      .slice(0, SHOWN)
    const items = notices.map((item) =>
      element("li", "", element("span", "", textOf(item)), time(item.createdAt))
    )
    node.replaceChildren(
      element("h2", "", text("inbox.title")),
      items.length > 0
        ? element("ul", "history", ...items)
        : element("p", "muted", text("inbox.empty"))
    )
    node.hidden = false
  }

  async function open(): Promise<void> {
    if (closed || opening) return
    if (client) {
      if (!listed) await load()
      return
    }
    opening = true
    try {
      const session = await requestInboxSession(link)
      if (closed) return
      if (session.kind === "unavailable") return onUnavailable()
      if (session.kind !== "ok") return
      client = await connect(session.value)
      // Listening opens the connection. What arrives meanwhile is in the list that follows.
      client?.on("notifications.notification_received", ({ result }) => {
        onNotice()
        show([result, ...notices])
      })
      // Notifications that arrived while the connection was down.
      client?.on("socket.reconnect.resolved", () => void load())
      await load()
    } catch {
      // The library could not be loaded.
    } finally {
      opening = false
    }
  }

  return {
    node,
    open,
    close() {
      closed = true
      void client?.signOut()
    },
  }
}
