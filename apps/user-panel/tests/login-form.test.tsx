import { fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import { LoginForm } from "@/components/access/login-form";
import { destinationOf, isTenant } from "@/lib/routes";
import { loadTenant, loadToken } from "@/lib/storage";

const mockStore = new Map<string, string>();
let mockBroken = false;
jest.mock("expo-secure-store", () => ({
  getItemAsync: async (key: string) => mockStore.get(key) ?? null,
  setItemAsync: async (key: string, value: string) => {
    if (mockBroken) throw new Error("KeyStoreException");
    mockStore.set(key, value);
  },
  deleteItemAsync: async (key: string) => void mockStore.delete(key),
}));

const me = { id: "1", email: "ana@x.test", role: "read", must_change_password: false, merchant_name: "Uno" };
const realFetch = globalThis.fetch;
const fetchMock = jest.fn();

beforeEach(() => {
  mockStore.clear();
  mockBroken = false;
  fetchMock.mockReset().mockResolvedValue({
    ok: true,
    status: 200,
    headers: { get: () => null },
    json: async () => ({ me, token: "secret-token" }),
  });
  globalThis.fetch = fetchMock as unknown as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
});

async function enter(onLogin = jest.fn()) {
  await render(<LoginForm onLogin={onLogin} onSuspended={jest.fn()} />);
  await fireEvent.changeText(screen.getByLabelText("Comercio"), " Pizza-Uno ");
  await fireEvent.changeText(screen.getByLabelText("Correo"), "ana@x.test");
  await fireEvent.changeText(screen.getByLabelText("Contraseña"), "una frase larga");
  await fireEvent.press(screen.getByRole("button", { name: "Ingresar" }));
  return onLogin;
}

it("keeps the session of the phone in its protected storage", async () => {
  const onLogin = await enter();
  await waitFor(() => expect(onLogin).toHaveBeenCalledWith("pizza-uno", me));
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe("/api/pizza-uno/session");
  expect(JSON.parse(init.body)).toEqual({
    email: "ana@x.test",
    password: "una frase larga",
    client: "android",
  });
  expect(await loadTenant()).toBe("pizza-uno");
  expect(await loadToken("pizza-uno")).toBe("secret-token");
  expect([...mockStore.values()].sort()).toEqual(["pizza-uno", "secret-token"]);
});

it("explains that the phone could not keep it", async () => {
  mockBroken = true;
  const onLogin = await enter();
  expect(await screen.findByText(/Este equipo no pudo guardar la sesión/)).toBeTruthy();
  expect(onLogin).not.toHaveBeenCalled();
});

it("only accepts addresses of the merchant", () => {
  expect(destinationOf("uno", "/uno/orders/order_1?x=1")).toBe("/uno/orders/order_1?x=1");
  for (const next of [undefined, "", "/dos/orders", "/uno//evil", "/uno/\\evil", "//evil", "/uno/login"]) {
    expect(destinationOf("uno", next)).toBe("/uno/orders");
  }
  expect(["uno", "pizza-uno-2"].every(isTenant)).toBe(true);
  expect(["", "Uno", "-uno", "u--n", "a/b", "..", "a".repeat(64)].some(isTenant)).toBe(false);
});
