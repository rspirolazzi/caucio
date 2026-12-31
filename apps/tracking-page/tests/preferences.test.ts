import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { Preferences, Tracking } from "../src/api"
import { startApp } from "../src/app"

const STATUS = { label: "En camino", occurred_at: "2026-12-24T15:30:00.000Z" }
const EMAIL = { channel: "email", needs_linking: false } as const
const IN_APP = { channel: "in_app", needs_linking: false } as const
const SMS = { channel: "sms", needs_linking: false } as const
const TELEGRAM = { channel: "telegram", needs_linking: true } as const

function tracking(changes: Partial<Tracking> = {}): Tracking {
  return {
    merchant_name: "Pizzería Uno",
    order_reference: "R-100",
    status: STATUS,
    history: [STATUS],
    channels: [EMAIL, SMS],
    preferences: {},
    ...changes,
  }
}

const root = document.createElement("main")
const fetchMock = vi.fn()
let stop = () => {}

function reply(status: number, body: unknown): void {
  fetchMock.mockImplementationOnce(async () => new Response(JSON.stringify(body), { status }))
}

async function open(changes: Partial<Tracking> = {}): Promise<void> {
  reply(200, tracking(changes))
  window.history.replaceState(null, "", "/demo#t")
  stop = startApp(root)
  await vi.advanceTimersByTimeAsync(0)
}

async function refresh(changes: Partial<Tracking>): Promise<void> {
  reply(200, tracking(changes))
  await vi.advanceTimersByTimeAsync(30_000)
}

function option(event: string, label: string): HTMLInputElement {
  const group = [...root.querySelectorAll("fieldset")].find(
    (item) => item.querySelector("legend")?.textContent === event
  )
  const found = [...(group?.querySelectorAll("label") ?? [])].find(
    (item) => item.textContent === label
  )
  return found?.querySelector("input") as HTMLInputElement
}

async function press(label: string): Promise<void> {
  const button = [...root.querySelectorAll("button")].find((item) => item.textContent === label)
  button?.click()
  await vi.advanceTimersByTimeAsync(0)
}

const message = () => root.querySelector("[role=status]")?.textContent

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal("fetch", fetchMock)
  document.body.replaceChildren(root)
})

afterEach(() => {
  stop()
  fetchMock.mockReset()
  root.replaceChildren()
  vi.useRealTimers()
})

describe("preferences", () => {
  it("shows what is saved", async () => {
    await open({ preferences: { "order.status_changed": ["sms"], "order.cancelled": [] } })
    expect(option("Pedido recibido", "No avisarme").checked).toBe(true)
    expect(option("Cambios de estado", "SMS").checked).toBe(true)
    expect(option("Cambios de estado", "Email").checked).toBe(false)
    expect(option("Cancelación", "No avisarme").checked).toBe(true)
  })

  it("saves the choice of every event", async () => {
    await open()
    option("Pedido recibido", "Elegir canales").click()
    option("Pedido recibido", "SMS").click()
    option("Cancelación", "No avisarme").click()
    const expected: Preferences = { "order.created": ["sms"], "order.cancelled": [] }
    reply(200, expected)
    await press("Guardar")
    const [url, init] = fetchMock.mock.calls[1]
    expect([url, init.method]).toEqual(["/api/demo/tracking/preferences", "PUT"])
    expect(init.headers["X-Tracking-Token"]).toBe("t")
    expect(JSON.parse(init.body)).toEqual(expected)
    expect(message()).toContain("Guardamos")
  })

  it("asks for a channel before saving", async () => {
    await open()
    option("Cancelación", "Elegir canales").click()
    await press("Guardar")
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(message()).toContain("Cancelación")
  })

  it("keeps unsaved changes when the order is updated", async () => {
    await open()
    option("Cancelación", "No avisarme").click()
    await refresh({ status: { ...STATUS, label: "Entregado" }, channels: [EMAIL] })
    expect(root.querySelector(".status-label")?.textContent).toBe("Entregado")
    expect(option("Cancelación", "No avisarme").checked).toBe(true)
    expect(option("Cambios de estado", "SMS")).toBeUndefined()
  })

  it.each([
    [422, "dejó de estar disponible"],
    [500, "No pudimos guardar"],
  ])("explains a %s and lets the person try again", async (status, expected) => {
    await open()
    reply(status, {})
    await press("Guardar")
    expect(message()).toContain(expected)
    expect(root.querySelector<HTMLButtonElement>(".preferences > button")?.disabled).toBe(false)
  })

  it("closes the page when the link stops working", async () => {
    await open()
    reply(410, {})
    await press("Guardar")
    expect(root.querySelector("h1")?.textContent).toContain("no está disponible")
    await vi.advanceTimersByTimeAsync(60_000)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it("shows a saved channel that is not available now", async () => {
    await open({ channels: [EMAIL], preferences: { "order.cancelled": ["sms"] } })
    expect(option("Cancelación", "SMS (no disponible por ahora)").checked).toBe(true)
  })

  it("offers this page and explains the automatic mode", async () => {
    await open({ channels: [IN_APP, EMAIL] })
    expect(option("Cancelación", "Esta página").checked).toBe(false)
    expect(root.querySelector(".preferences")?.textContent).toContain("si no, por email")
  })

  it("explains that there are no channels", async () => {
    await open({ channels: [] })
    expect(root.querySelector("fieldset")).toBeNull()
    expect(root.querySelector(".preferences")?.textContent).toContain("todavía no tiene canales")
  })
})

describe("telegram", () => {
  it("is offered as a channel only after linking it", async () => {
    await open({ channels: [EMAIL, TELEGRAM] })
    expect(option("Cancelación", "Telegram")).toBeUndefined()
    reply(201, { url: "https://t.me/shop_bot?start=abc" })
    await press("Vincular Telegram")
    const anchor = root.querySelector<HTMLAnchorElement>(".telegram a")
    expect(anchor?.href).toBe("https://t.me/shop_bot?start=abc")
    expect(anchor?.rel).toBe("noopener noreferrer")
    await refresh({ channels: [EMAIL, { ...TELEGRAM, needs_linking: false }] })
    expect(root.querySelector(".telegram")).toBeNull()
    expect(option("Cancelación", "Telegram").checked).toBe(false)
  })

  it.each([
    [503, {}],
    [201, { url: "javascript:alert(1)" }],
  ])("explains a failure (%s)", async (status, body) => {
    await open({ channels: [TELEGRAM] })
    reply(status, body)
    await press("Vincular Telegram")
    expect(root.querySelector(".telegram a")).toBeNull()
    expect(message()).toContain("No pudimos generar")
  })
})
