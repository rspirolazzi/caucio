import { readFileSync } from "node:fs";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type FormEvent, useState } from "react";
import { expect, it, vi } from "vitest";
import { Button } from "@/components/button";
import { CopyText } from "@/components/copy-text";
import { Dialog } from "@/components/dialog";
import { Field } from "@/components/field";
import { ErrorNotice, Notice } from "@/components/notice";
import { Status } from "@/components/status";
import { Table } from "@/components/table";
import { ApiError } from "@/lib/api/errors";

it("uses the current tokens of the brand", () => {
  const read = (file: string) => readFileSync(file, "utf-8").replaceAll("\r\n", "\n");
  expect(read("src/app/tokens.css")).toBe(read("../../brand/tokens/tokens.css"));
});

it("ties a control to its label, hint and error", () => {
  render(
    <Field label="Motivo" hint="Queda en el historial" error="Escribí el motivo">
      {(control) => <input {...control} />}
    </Field>,
  );
  const input = screen.getByRole("textbox", { name: "Motivo" });
  expect(input).toBeInvalid();
  expect(input).toHaveAccessibleDescription("Queda en el historial Escribí el motivo");
});

it("does not send twice while it waits, and keeps the focus", async () => {
  const send = vi.fn((event: FormEvent) => event.preventDefault());
  const form = (busy: boolean) => (
    <form onSubmit={send}>
      <Button type="submit" busy={busy}>
        Crear comercio
      </Button>
    </form>
  );
  const { rerender } = render(form(false));
  const button = screen.getByRole("button", { name: "Crear comercio" });
  await userEvent.click(button);
  rerender(form(true));
  await userEvent.click(button);
  await userEvent.keyboard("{Enter}");
  expect(send).toHaveBeenCalledTimes(1);
  expect(button).toHaveFocus();
  expect(button).toHaveAttribute("aria-disabled", "true");
});

it("names the rows and columns of a table, and says when it is empty", () => {
  const columns = [
    { header: "Comercio", cell: (row: { name: string; plan: string }) => row.name },
    { header: "Plan", cell: (row: { name: string; plan: string }) => row.plan },
  ];
  const table = (rows: { name: string; plan: string }[]) => (
    <Table
      caption="Comercios"
      columns={columns}
      rows={rows}
      rowKey={(row) => row.name}
      empty="Todavía no hay comercios"
    />
  );
  const { rerender } = render(table([{ name: "Pizzería Sur", plan: "Pro" }]));
  expect(screen.getByRole("table", { name: "Comercios" })).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "Plan" })).toBeInTheDocument();
  expect(screen.getByRole("rowheader", { name: "Pizzería Sur" })).toBeInTheDocument();
  rerender(table([]));
  expect(screen.getByRole("cell", { name: "Todavía no hay comercios" })).toBeInTheDocument();
});

it("shows a status with an icon and a text", () => {
  const { container } = render(<Status tone="danger" label="Falló" />);
  expect(screen.getByText("Falló")).toBeInTheDocument();
  expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
});

it("explains an error with its reference and without the code", async () => {
  const retry = vi.fn();
  render(
    <ErrorNotice
      title="No se pudo cargar la licencia"
      error={new ApiError(503, "LICENSE_SERVICE_UNAVAILABLE", "ref-1")}
      onRetry={retry}
    />,
  );
  const alert = screen.getByRole("alert");
  expect(alert).toHaveTextContent("Keygate no respondió");
  expect(alert).toHaveTextContent("Referencia: ref-1");
  expect(alert).not.toHaveTextContent("LICENSE_SERVICE_UNAVAILABLE");
  await userEvent.click(within(alert).getByRole("button", { name: "Reintentar" }));
  expect(retry).toHaveBeenCalledOnce();
});

it("does not interrupt for something that went well", () => {
  render(<Notice tone="ok" title="Comercio creado" />);
  expect(screen.getByRole("status")).toHaveTextContent("Comercio creado");
  expect(screen.queryByRole("alert")).toBeNull();
});

function Example() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>Suspender</Button>
      {open && (
        <Dialog
          title="Suspender Pizzería Sur"
          onClose={() => setOpen(false)}
          actions={<Button onClick={() => setOpen(false)}>Volver</Button>}
        >
          <input aria-label="Motivo" />
        </Dialog>
      )}
    </>
  );
}

it("returns the focus when a dialog closes, with a button or with Escape", async () => {
  render(<Example />);
  const opener = screen.getByRole("button", { name: "Suspender" });
  for (const close of [
    () => userEvent.click(screen.getByRole("button", { name: "Volver" })),
    () => userEvent.keyboard("{Escape}"),
  ]) {
    await userEvent.click(opener);
    expect(screen.getByRole("dialog", { name: "Suspender Pizzería Sur" })).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Motivo" })).toHaveFocus();
    await close();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(opener).toHaveFocus();
  }
});

it("does not close with Escape a dialog that must be answered", async () => {
  render(
    <Dialog title="Contraseña temporal" actions={<Button>Ya la guardé</Button>}>
      <p>No se vuelve a mostrar.</p>
    </Dialog>,
  );
  await userEvent.keyboard("{Escape}");
  expect(screen.getByRole("dialog")).toBeVisible();
});

it("copies a text, and says so when it cannot", async () => {
  const user = userEvent.setup();
  render(<CopyText label="la contraseña" value="abc-123" />);
  const button = screen.getByRole("button", { name: "Copiar la contraseña" });
  await user.click(button);
  expect(await navigator.clipboard.readText()).toBe("abc-123");
  expect(screen.getByRole("status")).toHaveTextContent("Copiado");
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValueOnce(new Error("denied"));
  await user.click(button);
  expect(screen.getByRole("status")).toHaveTextContent("No se pudo copiar");
});
