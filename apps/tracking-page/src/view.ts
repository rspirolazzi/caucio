import type { Tracking } from "./api"
import texts from "./i18n/es-AR.json"

export type TextKey = keyof typeof texts

export function text(key: TextKey, values: Record<string, string> = {}): string {
  return texts[key].replace(/\{(\w+)\}/g, (placeholder, name: string) => values[name] ?? placeholder)
}

/** Content always goes in as text, never as HTML. */
export function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className: string,
  ...children: (Node | string)[]
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag)
  if (className) node.className = className
  node.append(...children)
  return node
}

export function time(value: string): HTMLTimeElement {
  const formatted = new Intl.DateTimeFormat("es-AR", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value))
  const node = element("time", "", formatted)
  node.dateTime = value
  return node
}

export function renderLoading(root: HTMLElement): void {
  root.replaceChildren(element("p", "muted", text("page.loading")))
}

export function renderUnavailable(root: HTMLElement): void {
  // The order that was open must not stay in the title.
  document.title = text("page.title")
  root.replaceChildren(
    element("h1", "", text("unavailable.title")),
    element("p", "muted", text("unavailable.body"))
  )
}

export function renderError(root: HTMLElement, retry: () => void): void {
  const button = element("button", "", text("error.retry"))
  button.type = "button"
  button.addEventListener("click", retry)
  root.replaceChildren(
    element("h1", "", text("error.title")),
    element("p", "muted", text("error.body")),
    button
  )
}

export function renderTracking(root: HTMLElement, tracking: Tracking): void {
  document.title = `${text("page.order", { order: tracking.order_reference })} · ${tracking.merchant_name}`
  const status = element(
    "section",
    "status",
    element("h2", "", text("page.status")),
    element("p", "status-label", tracking.status.label),
    element("p", "muted", time(tracking.status.occurred_at))
  )
  // Announced by screen readers when the state changes.
  status.setAttribute("aria-live", "polite")
  const history = element(
    "ol",
    "history",
    ...[...tracking.history]
      .reverse()
      .map((entry) =>
        element("li", "", element("span", "", entry.label), time(entry.occurred_at))
      )
  )
  root.replaceChildren(
    element(
      "header",
      "",
      element("p", "merchant", tracking.merchant_name),
      element("h1", "", text("page.order", { order: tracking.order_reference }))
    ),
    status,
    element("section", "", element("h2", "", text("page.history")), history)
  )
}
