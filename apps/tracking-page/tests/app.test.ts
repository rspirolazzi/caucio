import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { readLink } from "../src/api"
import { startApp } from "../src/app"

const TRACKING = {
  merchant_name: "Pizzería Uno",
  order_reference: "R-100",
  status: { label: "En camino", occurred_at: "2026-12-24T15:30:00.000Z" },
  history: [
    { label: "Creado", occurred_at: "2026-12-24T15:00:00.000Z" },
    { label: "En camino", occurred_at: "2026-12-24T15:30:00.000Z" },
  ],
  channels: [],
  preferences: {},
}

const root = document.createElement("main")
const fetchMock = vi.fn()
let stop = () => {}

function reply(status: number, body: unknown = {}): void {
  fetchMock.mockImplementationOnce(async () => new Response(JSON.stringify(body), { status }))
}

async function open(url: string): Promise<void> {
  window.history.replaceState(null, "", url)
  stop = startApp(root)
  await vi.advanceTimersByTimeAsync(0)
}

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

describe("link", () => {
  it.each([
    ["/demo", "#a.b", { slug: "demo", token: "a.b" }],
    ["/demo/", "#a.b", { slug: "demo", token: "a.b" }],
    ["/demo", "", null],
    ["/", "#a.b", null],
    ["/demo/../x", "#a.b", null],
    ["/a/b", "#a.b", null],
    ["/demo", "#a\nb", null],
  ])("reads %s%s", (pathname, hash, expected) => {
    expect(readLink({ pathname, hash })).toEqual(expected)
  })
})

describe("page", () => {
  it("shows the state and the history, newest first", async () => {
    reply(200, TRACKING)
    await open("/demo#id.signature")
    expect(root.querySelector("h1")?.textContent).toBe("Pedido R-100")
    expect(root.querySelector(".status-label")?.textContent).toBe("En camino")
    const history = [...root.querySelectorAll(".history li span")].map((item) => item.textContent)
    expect(history).toEqual(["En camino", "Creado"])
  })

  it("sends the token in a header and never in the address", async () => {
    reply(200, TRACKING)
    await open("/demo#id.signature")
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe("/api/demo/tracking")
    expect(init.headers).toEqual({ "X-Tracking-Token": "id.signature" })
  })

  it("shows data of the merchant as text", async () => {
    reply(200, { ...TRACKING, merchant_name: "<img src=x onerror=alert(1)>" })
    await open("/demo#t")
    expect(root.querySelector("img")).toBeNull()
    expect(root.querySelector(".merchant")?.textContent).toContain("<img")
  })

  it("gives one single message for every unavailable link", async () => {
    const messages = new Set<string | null>()
    for (const status of [410, 404]) {
      reply(status)
      await open("/demo#t")
      messages.add(root.textContent)
      stop()
    }
    await open("/demo")
    messages.add(root.textContent)
    expect(messages.size).toBe(1)
    expect([...messages][0]).toContain("no está disponible")
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it("lets the consumer retry after a failure", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("offline"))
    await open("/demo#t")
    reply(200, TRACKING)
    root.querySelector("button")?.click()
    await vi.advanceTimersByTimeAsync(0)
    expect(root.querySelector(".status-label")?.textContent).toBe("En camino")
  })

  it("refreshes the state and keeps it if a refresh fails", async () => {
    reply(200, TRACKING)
    await open("/demo#t")
    reply(429)
    await vi.advanceTimersByTimeAsync(30_000)
    expect(root.querySelector(".status-label")?.textContent).toBe("En camino")
    reply(200, { ...TRACKING, status: { ...TRACKING.status, label: "Entregado" } })
    await vi.advanceTimersByTimeAsync(30_000)
    expect(root.querySelector(".status-label")?.textContent).toBe("Entregado")
  })

  it("does not refresh while it is hidden or after the link stops working", async () => {
    reply(200, TRACKING)
    await open("/demo#t")
    const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden")
    await vi.advanceTimersByTimeAsync(120_000)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    visibility.mockReturnValue("visible")
    reply(410)
    expect(document.title).toContain("R-100")
    document.dispatchEvent(new Event("visibilitychange"))
    await vi.advanceTimersByTimeAsync(120_000)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(root.textContent).toContain("no está disponible")
    expect(document.title).not.toContain("R-100")
    visibility.mockRestore()
  })
})
