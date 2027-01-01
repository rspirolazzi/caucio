import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { startApp } from "../src/app"

type Listener = (event: unknown) => void
interface Options {
  apiUrl: string
  socketUrl: string
  socketOptions: { path: string }
  initialToken: string
  getToken: () => Promise<string | null>
}

const novu = vi.hoisted(() => ({
  clients: [] as { options: unknown; listeners: Map<string, unknown>; signOut: () => void }[],
  list: vi.fn(),
}))

vi.mock("@novu/js", () => ({
  Novu: class {
    options: unknown
    listeners = new Map<string, unknown>()
    signOut = vi.fn(async () => {})
    notifications = { list: novu.list }
    constructor(options: unknown) {
      this.options = options
      novu.clients.push(this)
    }
    on(name: string, listener: unknown): void {
      this.listeners.set(name, listener)
    }
  },
}))

const AT = "2026-12-24T15:30:00.000Z"
const TRACKING = {
  merchant_name: "Pizzería Uno",
  order_reference: "R-100",
  status: { label: "Listo", occurred_at: AT },
  history: [{ label: "Listo", occurred_at: AT }],
  channels: [{ channel: "in_app", needs_linking: false }],
  preferences: {},
}
const SESSION = {
  token: "first",
  application_identifier: "app-1",
  api_url: "https://track.example.com/novu",
  socket_url: "https://track.example.com/novu",
}

const root = document.createElement("main")
/** Answers of the API, by path. */
let answers: Record<string, () => Response>
const fetchMock = vi.fn(async (url: string) => answers[url]())
let stop = () => {}

const json = (status: number, body: unknown = {}) => () =>
  new Response(JSON.stringify(body), { status })
const calls = (path: string) => fetchMock.mock.calls.filter(([url]) => url === path).length
const options = (index = 0) => novu.clients[index].options as Options
const emit = (name: string, event: unknown = {}) =>
  (novu.clients[0].listeners.get(name) as Listener)(event)
const inbox = () => root.querySelector<HTMLElement>(".inbox")
const ORDER = "/api/demo/tracking"
const OPEN = "/api/demo/tracking/inbox-session"

function notices(...bodies: string[]): void {
  novu.list.mockResolvedValue({
    data: { notifications: bodies.map((body) => ({ id: body, body, createdAt: AT })) },
  })
}

async function settle(): Promise<void> {
  // The import of the library is not under the fake timers.
  await vi.dynamicImportSettled()
  await vi.advanceTimersByTimeAsync(0)
}

async function open(): Promise<void> {
  window.history.replaceState(null, "", "/demo#t")
  stop = startApp(root)
  await vi.advanceTimersByTimeAsync(0)
  await settle()
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal("fetch", fetchMock)
  document.body.replaceChildren(root)
  novu.clients.length = 0
  answers = { [ORDER]: json(200, TRACKING), [OPEN]: json(201, SESSION) }
  notices("Tu pedido está listo")
})

afterEach(() => {
  stop()
  fetchMock.mockClear()
  novu.list.mockReset()
  root.replaceChildren()
  vi.useRealTimers()
})

describe("inbox", () => {
  it("shows the notifications of the order as text", async () => {
    notices("<img src=x onerror=alert(1)>")
    await open()
    expect(inbox()?.hidden).toBe(false)
    expect(inbox()?.querySelector("img")).toBeNull()
    expect(inbox()?.querySelector("li span")?.textContent).toContain("<img")
  })

  it("uses the text that was sent, not the one that Novu escaped", async () => {
    novu.list.mockResolvedValue({
      data: { notifications: [{ body: "A &amp; B", data: { text: "A & B" }, createdAt: AT }] },
    })
    await open()
    expect(inbox()?.querySelector("li span")?.textContent).toBe("A & B")
  })

  it("connects through the address of the page", async () => {
    await open()
    expect(options()).toMatchObject({
      apiUrl: "https://track.example.com/novu",
      socketUrl: "https://track.example.com",
      socketOptions: { path: "/novu/socket.io" },
      initialToken: "first",
    })
  })

  it("updates the order as soon as a notification arrives", async () => {
    await open()
    answers[ORDER] = json(200, { ...TRACKING, status: { label: "En camino", occurred_at: AT } })
    const result = { id: "new", body: "Tu pedido está en camino", createdAt: AT.replace("15", "16") }
    emit("notifications.notification_received", { result })
    // Received twice, for example after connecting again.
    emit("notifications.notification_received", { result })
    expect(inbox()?.querySelector("li span")?.textContent).toBe("Tu pedido está en camino")
    expect(novu.list).toHaveBeenCalledTimes(1)
    await settle()
    expect(root.querySelector(".status-label")?.textContent).toBe("En camino")
    expect(inbox()?.querySelectorAll("li")).toHaveLength(2)
    expect(novu.clients).toHaveLength(1)
  })

  it("recovers what arrived while the connection was down", async () => {
    await open()
    notices("Otro aviso", "Tu pedido está listo")
    emit("socket.reconnect.resolved")
    await settle()
    expect(inbox()?.querySelectorAll("li")).toHaveLength(2)
  })

  it("asks for a new token each time, and closes the page when the link stops working", async () => {
    await open()
    answers[OPEN] = json(201, { ...SESSION, token: "second" })
    expect(await options().getToken()).toBe("second")
    answers[OPEN] = json(503)
    await expect(options().getToken()).rejects.toThrow()
    answers[OPEN] = json(410)
    expect(await options().getToken()).toBeNull()
    expect(root.textContent).toContain("no está disponible")
    expect(novu.clients[0].signOut).toHaveBeenCalled()
  })

  it("leaves the page working if it fails, and tries again", async () => {
    answers[OPEN] = json(503)
    await open()
    expect(root.querySelector(".status-label")?.textContent).toBe("Listo")
    expect(inbox()?.hidden).toBe(true)
    answers[OPEN] = json(201, SESSION)
    await vi.advanceTimersByTimeAsync(30_000)
    await settle()
    expect(inbox()?.hidden).toBe(false)
  })

  it("is not opened if the merchant turned it off, and closes when that happens", async () => {
    await open()
    answers[ORDER] = json(200, { ...TRACKING, channels: [] })
    await vi.advanceTimersByTimeAsync(30_000)
    expect(inbox()).toBeNull()
    expect(novu.clients[0].signOut).toHaveBeenCalled()
    stop()
    const before = calls(OPEN)
    await open()
    expect(calls(OPEN)).toBe(before)
  })
})
