import { type Link, type Tracking, fetchTracking, readLink } from "./api"
import { type Inbox, createInbox } from "./inbox"
import { type PreferencesPanel, createPreferencesPanel } from "./preferences"
import { renderError, renderLoading, renderTracking, renderUnavailable } from "./view"

const REFRESH_MS = 30_000

/** Show the order of the current link and keep it up to date. Returns how to stop. */
export function startApp(root: HTMLElement): () => void {
  let shown: string | null = null
  let panel: PreferencesPanel | null = null
  let inbox: Inbox | null = null
  const order = document.createElement("div")
  let run = 0
  let timer: number | undefined

  async function load(): Promise<void> {
    window.clearTimeout(timer)
    const current = ++run
    const link = readLink(window.location)
    if (!link) {
      close()
      return
    }
    if (shown === null) renderLoading(root)
    const result = await fetchTracking(link)
    // The link changed or there is a newer request.
    if (current !== run) return
    if (result.kind === "unavailable") {
      close()
      return
    }
    if (result.kind === "ok") show(link, result.value)
    // A failed refresh keeps what is already on screen.
    else if (shown === null) renderError(root, () => void load())
    timer = window.setTimeout(refresh, REFRESH_MS)
  }

  /** Final: the link does not work. */
  function close(): void {
    run++
    window.clearTimeout(timer)
    reset()
    renderUnavailable(root)
  }

  /** Forget the order that is on screen. */
  function reset(): void {
    shown = null
    inbox?.close()
    inbox = null
  }

  function updateInbox(link: Link, { channels }: Tracking): void {
    if (!channels.some((item) => item.channel === "in_app")) {
      inbox?.close()
      inbox?.node.remove()
      inbox = null
      return
    }
    if (!inbox) {
      inbox = createInbox(link, { onNotice: () => void load(), onUnavailable: close })
      order.after(inbox.node)
    }
    void inbox.open()
  }

  function show(link: Link, tracking: Tracking): void {
    render(link, tracking)
    updateInbox(link, tracking)
  }

  function render(link: Link, tracking: Tracking): void {
    const next = JSON.stringify(tracking)
    if (next === shown) return
    if (shown === null || !panel) {
      panel = createPreferencesPanel(link, close)
      root.replaceChildren(order, panel.node)
    }
    shown = next
    renderTracking(order, tracking)
    panel.update(tracking)
  }

  function refresh(): void {
    // A hidden page is updated when it is shown again.
    if (document.visibilityState === "visible") void load()
  }

  function changeLink(): void {
    reset()
    void load()
  }

  window.addEventListener("hashchange", changeLink)
  document.addEventListener("visibilitychange", refresh)
  void load()
  return () => {
    run++
    window.clearTimeout(timer)
    reset()
    window.removeEventListener("hashchange", changeLink)
    document.removeEventListener("visibilitychange", refresh)
  }
}
