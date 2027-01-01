import {
  EVENTS,
  type Channel,
  type EventType,
  type Link,
  type Preferences,
  type Tracking,
  requestTelegramLink,
  savePreferences,
} from "./api"
import { type TextKey, element, text } from "./view"

type Mode = "default" | "custom" | "none"
interface Choice {
  mode: Mode
  channels: Set<Channel>
}

/** These notifications are off unless the person turns them on. */
const OFF_BY_DEFAULT: EventType = "order.created"

export interface PreferencesPanel {
  node: HTMLElement
  /** New data of the server. It never discards what the person changed and did not save. */
  update(tracking: Pick<Tracking, "channels" | "preferences">): void
}

function toChoice(event: EventType, saved: Channel[] | undefined): Choice {
  const channels = new Set(saved)
  if (channels.size > 0) return { mode: "custom", channels }
  return { mode: saved || event === OFF_BY_DEFAULT ? "none" : "default", channels }
}

function button(key: TextKey, className: string, onClick: () => void): HTMLButtonElement {
  const node = element("button", className, text(key))
  node.type = "button"
  node.addEventListener("click", onClick)
  return node
}

export function createPreferencesPanel(link: Link, onUnavailable: () => void): PreferencesPanel {
  const node = element("section", "preferences")
  const message = element("p", "muted")
  message.setAttribute("role", "status")
  const telegramMessage = element("p", "muted")
  telegramMessage.setAttribute("role", "status")
  let offered: Tracking["channels"] = []
  let choices = new Map<EventType, Choice>()
  let edited = false
  let received = ""
  let telegramUrl: string | null = null

  function edit(change: () => void): void {
    change()
    edited = true
    message.textContent = ""
  }

  function option(
    type: "radio" | "checkbox",
    name: string,
    label: string,
    checked: boolean,
    onChange: (checked: boolean) => void
  ): HTMLLabelElement {
    const input = element("input", "")
    input.type = type
    input.name = name
    input.checked = checked
    input.addEventListener("change", () => edit(() => onChange(input.checked)))
    return element("label", "option", input, label)
  }

  function channelOptions(event: EventType, choice: Choice): HTMLElement {
    const usable = offered
      .filter((item) => !item.needs_linking)
      .map((item) => item.channel)
    // A saved channel that is not available now stays visible, to be able to remove it.
    const missing = [...choice.channels].filter((channel) => !usable.includes(channel))
    const list = element(
      "div",
      "channels",
      ...[...usable, ...missing].map((channel) => {
        const name = text(`channel.${channel}`)
        const label = missing.includes(channel) ? text("channel.missing", { channel: name }) : name
        return option("checkbox", `${event}.${channel}`, label, choice.channels.has(channel), (on) => {
          if (on) choice.channels.add(channel)
          else choice.channels.delete(channel)
        })
      })
    )
    list.hidden = choice.mode !== "custom"
    return list
  }

  /** The automatic mode uses this page while it is open, and otherwise the email. */
  function modeName(mode: Mode): string {
    const inApp = offered.some((item) => item.channel === "in_app")
    const email = offered.some((item) => item.channel === "email")
    if (mode !== "default" || !inApp) return text(`mode.${mode}`)
    return text(email ? "mode.default_both" : "mode.default_in_app")
  }

  function eventOptions(event: EventType): HTMLElement {
    const choice = choices.get(event) as Choice
    const list = channelOptions(event, choice)
    const modes: Mode[] = event === OFF_BY_DEFAULT ? ["none", "custom"] : ["default", "custom", "none"]
    return element(
      "fieldset",
      "",
      element("legend", "", text(`event.${event}`)),
      ...modes.flatMap((mode) => {
        const item = option("radio", event, modeName(mode), choice.mode === mode, () => {
          choice.mode = mode
          list.hidden = mode !== "custom"
        })
        return mode === "custom" ? [item, list] : [item]
      })
    )
  }

  function telegram(): HTMLElement[] {
    if (!offered.some((item) => item.channel === "telegram" && item.needs_linking)) return []
    const box = element("div", "telegram", element("p", "", text("telegram.help")))
    if (telegramUrl) {
      const anchor = element("a", "", text("telegram.open"))
      anchor.href = telegramUrl
      anchor.target = "_blank"
      anchor.rel = "noopener noreferrer"
      box.append(anchor, element("p", "muted", text("telegram.next")))
    } else {
      const start = button("telegram.link", "secondary", () => void linkTelegram(start))
      box.append(start, telegramMessage)
    }
    return [box]
  }

  function render(): void {
    const title = element("h2", "", text("preferences.title"))
    if (offered.length === 0) {
      node.replaceChildren(title, element("p", "muted", text("preferences.empty")))
      return
    }
    const save = button("preferences.save", "", () => void submit(save))
    node.replaceChildren(title, ...telegram(), ...EVENTS.map(eventOptions), save, message)
  }

  async function linkTelegram(source: HTMLButtonElement): Promise<void> {
    source.disabled = true
    const result = await requestTelegramLink(link)
    if (result.kind === "unavailable") return onUnavailable()
    if (result.kind === "ok") {
      telegramUrl = result.value.url
      telegramMessage.textContent = ""
      render()
      node.querySelector<HTMLElement>(".telegram a")?.focus()
      return
    }
    telegramMessage.textContent = text("telegram.error")
    source.disabled = false
  }

  async function submit(source: HTMLButtonElement): Promise<void> {
    const body: Preferences = {}
    for (const [event, { mode, channels }] of choices) {
      if (mode === "custom" && channels.size === 0) {
        message.textContent = text("preferences.choose", { event: text(`event.${event}`) })
        return
      }
      if (mode === "custom") body[event] = [...channels]
      else if (mode === "none" && event !== OFF_BY_DEFAULT) body[event] = []
    }
    source.disabled = true
    // Set before sending: a change made while it is being saved is not lost.
    edited = false
    const result = await savePreferences(link, body)
    source.disabled = false
    if (result.kind === "unavailable") return onUnavailable()
    if (result.kind !== "ok") edited = true
    message.textContent = text(
      result.kind === "ok"
        ? "preferences.saved"
        : result.kind === "rejected"
          ? "preferences.rejected"
          : "preferences.error"
    )
  }

  return {
    node,
    update({ channels, preferences }) {
      const next = JSON.stringify([channels, preferences])
      if (next === received) return
      received = next
      offered = channels
      if (!channels.some((item) => item.channel === "telegram" && item.needs_linking)) {
        telegramUrl = null
      }
      if (!edited) {
        choices = new Map(EVENTS.map((event) => [event, toChoice(event, preferences[event])]))
      }
      render()
    },
  }
}
