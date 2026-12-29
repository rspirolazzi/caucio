import { act, fireEvent, render, screen } from "@testing-library/react-native";
import { setStringAsync } from "expo-clipboard";
import { StyleSheet, Text } from "react-native";
import { Button } from "@/components/button";
import { CopyText } from "@/components/copy-text";
import { Dialog } from "@/components/dialog";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { ResourceList } from "@/components/resource-list";
import { ChannelChip, OrderStatus } from "@/components/status";
import { TOUCH } from "@/components/theme";
import messages from "@/i18n/es-AR.json";
import { noteRead } from "@/lib/api/connection";
import { ApiError } from "@/lib/api/errors";

jest.mock("expo-clipboard", () => ({ setStringAsync: jest.fn() }));

const lost = new ApiError(0, "NETWORK_ERROR");
afterEach(async () => {
  await act(async () => noteRead());
});

describe("Button", () => {
  it("can be touched, unless it waits or it is disabled", async () => {
    const press = jest.fn();
    const { rerender } = await render(<Button label="Guardar" onPress={press} />);
    const button = () => screen.getByRole("button", { name: "Guardar" });
    expect(StyleSheet.flatten(button().props.style).minHeight).toBeGreaterThanOrEqual(TOUCH);
    await fireEvent.press(button());
    expect(press).toHaveBeenCalledTimes(1);
    for (const blocked of [{ busy: true }, { disabled: true }]) {
      await rerender(<Button label="Guardar" onPress={press} {...blocked} />);
      await fireEvent.press(button());
      expect(button()).toBeDisabled();
    }
    expect(press).toHaveBeenCalledTimes(1);
  });

  it("waits for the connection only if it changes something", async () => {
    await render(
      <>
        <Button label="Avanzar" onPress={jest.fn()} needsConnection />
        <Button label="Cancelar" onPress={jest.fn()} />
      </>,
    );
    const action = () => screen.getByRole("button", { name: "Avanzar" });
    await act(async () => noteRead(lost));
    expect(action()).toBeEnabled();
    await act(async () => noteRead(lost));
    expect(action()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancelar" })).toBeEnabled();
    await act(async () => noteRead());
    expect(action()).toBeEnabled();
  });
});

it("ties a field to its label and shows its error", async () => {
  const change = jest.fn();
  await render(<Field label="Correo" error="Falta el correo" onChangeText={change} />);
  await fireEvent.changeText(screen.getByLabelText("Correo"), "ana@x.test");
  expect(change).toHaveBeenCalledWith("ana@x.test");
  expect(screen.getByText("Falta el correo")).toBeTruthy();
});

it("shows every state and channel with its text", async () => {
  await render(
    <>
      <OrderStatus code="IN_TRANSIT" label="En camino" />
      <OrderStatus code="CUSTOM_BAKING" label="En el horno" />
      <OrderStatus code="toString" label="Raro" />
      <ChannelChip channel="uber_eats" />
      <ChannelChip channel="otro" />
    </>,
  );
  for (const text of ["En camino", "En el horno", "Raro", "Uber Eats", "otro"]) {
    expect(screen.getByText(text)).toBeTruthy();
  }
});

it("explains an error with its reference and never with the text of the API", async () => {
  const retry = jest.fn();
  await render(
    <ErrorNotice
      title="No se pudo guardar"
      error={new ApiError(409, "STALE_DATA", "ref-1")}
      onRetry={retry}
    />,
  );
  expect(screen.getByText(messages["error.STALE_DATA"])).toBeTruthy();
  expect(screen.getByText("ref-1")).toBeTruthy();
  await fireEvent.press(screen.getByRole("button", { name: "Reintentar" }));
  expect(retry).toHaveBeenCalledTimes(1);
});

it("closes a dialog with its buttons or the back button", async () => {
  const close = jest.fn();
  await render(
    <Dialog
      title="¿Cancelar el pedido 12?"
      onClose={close}
      actions={<Button label="Cancelar el pedido" onPress={jest.fn()} variant="danger" />}
    />,
  );
  expect(screen.getByRole("heading", { name: "¿Cancelar el pedido 12?" })).toBeTruthy();
  await fireEvent(screen.getByLabelText("¿Cancelar el pedido 12?"), "requestClose");
  expect(close).toHaveBeenCalledTimes(1);
});

describe("ResourceList", () => {
  const list = (items: { id: string }[] | undefined, error?: ApiError) => (
    <ResourceList
      label="Pedidos"
      items={items}
      error={error}
      renderItem={({ id }) => <Text>{`Pedido ${id}`}</Text>}
      empty="Todavía no hay pedidos"
      failure="No se pudieron cargar los pedidos"
      onRetry={jest.fn()}
    />
  );

  it("does not confuse loading, a failure and an empty list", async () => {
    const { rerender } = await render(list(undefined));
    expect(screen.getByText("Cargando…")).toBeTruthy();
    await rerender(list(undefined, lost));
    expect(screen.getByText("No se pudieron cargar los pedidos")).toBeTruthy();
    expect(screen.queryByText("Todavía no hay pedidos")).toBeNull();
    await rerender(list([]));
    expect(screen.getByText("Todavía no hay pedidos")).toBeTruthy();
  });

  it("keeps what was loaded when a refresh fails", async () => {
    await render(list([{ id: "7" }], lost));
    expect(screen.getByText("Pedido 7")).toBeTruthy();
    expect(screen.queryByText("No se pudieron cargar los pedidos")).toBeNull();
  });
});

it("tells whether the text was copied", async () => {
  const copy = jest.mocked(setStringAsync);
  await render(<CopyText label="la contraseña" value="abc" />);
  const button = screen.getByRole("button", { name: "Copiar la contraseña" });
  copy.mockResolvedValueOnce(true);
  await fireEvent.press(button);
  expect(await screen.findByText("Copiado")).toBeTruthy();
  expect(copy).toHaveBeenCalledWith("abc");
  copy.mockRejectedValueOnce(new Error("denied"));
  await fireEvent.press(button);
  expect(await screen.findByText(messages["copy.failed"])).toBeTruthy();
});
