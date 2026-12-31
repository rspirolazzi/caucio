"""The page of the simulator: the same as the control API, for a person. In Spanish."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from string import Template
from typing import Any
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError

from channel_simulator import control
from channel_simulator.state import State, now

TEMPLATES = {
    name: Template((Path(__file__).parent / "templates" / f"{name}.html").read_text("utf-8"))
    for name in ("layout", "home", "store")
}
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
}
SHOWN = 50

CHANNELS = {"rappi": "Rappi", "pedidosya": "PedidosYa"}
FAILURES = {
    "delay": ("Demorar", "Contesta después de los segundos indicados. La plataforma espera 4."),
    "error": ("Responder 500", "No hace lo que se le pide."),
    "lost_answer": ("Perder la respuesta", "Hace lo que se le pide, pero contesta 504."),
    "rate_limit": ("Responder 429", "Demasiadas solicitudes: pide esperar 5 segundos."),
    "credentials": ("Rechazar las claves", "En todo lo que se le pide, hasta apagarla."),
    "repeat_notices": ("Repetir avisos", "Envía dos veces el mismo aviso."),
    "shuffle_notices": (
        "Desordenar avisos",
        "El aviso espera hasta 30 segundos a que salga antes el siguiente del mismo pedido.",
    ),
}
STEPS = {
    "courier_at_store": "Repartidor en el local",
    "picked_up": "Retirado",
    "delivered": "Entregado",
    "modified": "Sumar un producto",
    "cancelled": "Cancelar",
}
# In the words of each channel, with what they mean.
STATUSES = {
    "SENT": "Espera respuesta",
    "TAKEN": "Aceptado",
    "READY_FOR_PICKUP": "Listo",
    "REJECTED": "Rechazado",
    "CANCELLED": "Cancelado",
    "TIMEOUT": "Vencido",
    "RECEIVED": "Espera respuesta",
    "ACCEPTED": "Aceptado",
    "DISPATCHED": "En camino",
}
ACTIONS = {
    "take": "Aceptar",
    "reject": "Rechazar",
    "ready": "Listo",
    "ACCEPTED": "Aceptar",
    "READY_FOR_PICKUP": "Listo",
    "DISPATCHED": "En camino",
    "CANCELLED": "Rechazar o cancelar",
}
DELIVERY = {"channel": "El canal", "merchant": "El comercio", "customer": "Retira el comprador"}
ERRORS = {
    "datos": "Revisá los datos: falta alguno o no es válido.",
    "local": "Ese local no existe. Al reiniciar el simulador se pierden todos.",
    "apagado": "Rappi apagó el local porque no contestó el control. Vuelve solo cuando contesta.",
    "pedido": "El pedido ya no puede hacer eso, o no existe.",
}

router = APIRouter()


def _state(request: Request) -> State:
    return request.app.state.simulator


def _render(name: str, status_code: int = 200, **values: str) -> HTMLResponse:
    """The values are already HTML."""
    body = TEMPLATES[name].substitute(values)
    return HTMLResponse(
        TEMPLATES["layout"].substitute(body=body), status_code=status_code, headers=HEADERS
    )


async def _form(request: Request) -> dict[str, str]:
    """Only from this page: another one open in the same browser could create orders."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Only from the page of the simulator")
    fields = parse_qs((await request.body()).decode("utf-8", "replace"))
    return {name: values[0].strip() for name, values in fields.items() if values[0].strip()}


def _back(error: str = "", place: str = "") -> Response:
    query = f"?error={error}" if error else ""
    return RedirectResponse(f"/{query}{'' if error else place}", status_code=303)


def _problem(exc: Exception, conflict: str) -> Response:
    status = exc.status_code if isinstance(exc, HTTPException) else 422
    return _back({404: "local", 409: conflict}.get(status, "datos"))


def _options(values: dict[str, str]) -> str:
    return "".join(
        f'<option value="{escape(value)}">{escape(text)}</option>' for value, text in values.items()
    )


def _table(headers: list[str], rows: list[list[str]], empty: str) -> str:
    """The cells are already HTML."""
    if not rows:
        return f'<p class="quiet">{empty}</p>'
    head = "".join(f'<th scope="col">{header}</th>' for header in headers)
    body = "".join(
        "<tr>"
        + "".join(
            f'<td data-name="{name}">{cell}</td>' for name, cell in zip(headers, row, strict=True)
        )
        + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _button(path: str, text: str, label: str = "", **values: str) -> str:
    fields = "".join(
        f'<input type="hidden" name="{name}" value="{escape(value)}">'
        for name, value in values.items()
    )
    name = f' aria-label="{escape(label)}"' if label else ""
    return (
        f'<form method="post" action="/page/{path}">{fields}'
        f"<button{name}>{escape(text)}</button></form>"
    )


def _time(value: str) -> str:
    return f'<time datetime="{escape(value)}">{escape(value[11:19])}</time>'


def _failures(state: State) -> str:
    rows = []
    for channel, channel_name in CHANNELS.items():
        for kind, (name, _) in FAILURES.items():
            if (channel, kind) not in state.failures.active:
                continue
            times = state.failures.active[channel, kind]  # type: ignore[index]
            left = "hasta apagarla" if times is None else f"quedan {times}"
            stop = _button(
                "failures/stop", "Apagar", f"Apagar {name} en {channel_name}",
                channel=channel, kind=kind,
            )
            rows.append([channel_name, name, left, stop])
    return _table(["Canal", "Falla", "Dura", "Acción"], rows, "Ninguna falla activa.")


async def _stores(request: Request) -> str:
    rows = []
    for store in await control.list_stores(request):
        status = "Sin conectar"
        if store["connected"]:
            status = "Conectado" if store["enabled"] else "Apagado por Rappi"
        if store["checked_at"]:
            status += f" · control de las {_time(store['checked_at'])}"
        address = "La plataforma la carga sola"
        if store["channel"] == "pedidosya":
            address = (
                '<form method="post" action="/page/webhook" class="line">'
                f'<input type="hidden" name="store_id" value="{escape(store["store_id"])}">'
                '<input type="url" name="url" required placeholder="https://…" '
                f'aria-label="Dirección de avisos del local {escape(store["store_id"])}">'
                "<button>Cargar</button></form>"
            )
        rows.append(
            [
                CHANNELS[store["channel"]],
                f"{escape(store['name'])}<br><code>{escape(store['store_id'])}</code>",
                status,
                address,
            ]
        )
    return _table(
        ["Canal", "Local", "Estado", "Dirección de avisos"], rows, "Todavía no hay locales."
    )


async def _orders(request: Request) -> str:
    state, rows = _state(request), []
    for order in reversed((await control.list_orders(request))[-SHOWN:]):
        channel, order_id = order["channel"], order["order_id"]
        status = escape(STATUSES.get(order["status"], order["status"]))
        if order["status"] == "SENT":
            age = (now() - state.orders[channel, order_id].created_at).total_seconds()
            status += f"<br>vence en {max(0, int(state.rappi_expiry_seconds - age))} s"
        elif order["events"]:
            status += f"<br><code>{escape(order['events'][0])}</code>"
        steps = "".join(
            _button(
                "advance", STEPS[step], f"{STEPS[step]}, pedido {order_id[:9]}",
                channel=channel, order_id=order_id, step=step,
            )
            for step in order["steps"]
        )
        rows.append(
            [
                _time(order["created_at"]),
                f'{CHANNELS[channel]}<br><code title="{escape(order_id)}">'
                f"{escape(order_id[:9])}</code>",
                DELIVERY[order["delivery_by"]],
                status,
                f'<div class="actions">{steps}</div>' if steps else "Terminado",
            ]
        )
    return _table(
        ["Hora", "Pedido", "Reparte", "Estado", "Qué pasa ahora"], rows, "Todavía no hay pedidos."
    )


def _result(item: dict[str, Any]) -> str:
    code = item["status_code"]
    failure = FAILURES[item["failure"]][0] if item.get("failure") else ""
    tone = "good" if code and code < 400 and not failure else "bad"
    text = str(code) if code else "Sin respuesta"
    return f'<span class="{tone}">{text}{f" · {escape(failure)}" if failure else ""}</span>'


def _received(state: State) -> str:
    rows = [
        [
            _time(item["at"]),
            CHANNELS[item["channel"]],
            f"<code>{escape(item['order_id'][:9])}</code>",
            escape(ACTIONS.get(item["action"], item["action"] or "?")),
            _result(item),
            "<details><summary>Ver</summary><pre>"
            f"{escape(json.dumps(item['body'], ensure_ascii=False, indent=2))}</pre></details>"
            if item["body"]
            else "—",
        ]
        for item in reversed(list(state.received)[-SHOWN:])
    ]
    return _table(
        ["Hora", "Canal", "Pedido", "Pidió", "Respuesta", "Contenido"],
        rows,
        "La plataforma todavía no pidió nada.",
    )


def _sent(state: State) -> str:
    rows = [
        [
            _time(item["at"]),
            CHANNELS[item["channel"]],
            f"<code>{escape(str(item['order_id'])[:9])}</code>",
            f"<code>{escape(item['event'])}</code>",
            _result(item),
        ]
        for item in reversed(list(state.sent)[-SHOWN:])
    ]
    return _table(
        ["Hora", "Canal", "Pedido", "Aviso", "La plataforma contestó"],
        rows,
        "Todavía no se envió ningún aviso.",
    )


@router.get("/")
async def home(request: Request, error: str = "") -> Response:
    state = _state(request)
    stores = {
        f"{store.channel}:{store.store_id}": f"{CHANNELS[store.channel]} · {store.name}"
        f" ({store.store_id})"
        for store in reversed(state.stores.values())
    }
    return _render(
        "home",
        error=f'<p role="alert" class="alert">{ERRORS[error]}</p>' if error in ERRORS else "",
        channels=_options(CHANNELS),
        kinds=_options({kind: name for kind, (name, _) in FAILURES.items()}),
        help="".join(f"<dt>{name}</dt><dd>{text}</dd>" for name, text in FAILURES.values()),
        delay=f"{state.failures.delay_seconds:g}",
        choices=_options(stores),
        delivery=_options(DELIVERY),
        disabled="" if stores else " disabled",
        failures=_failures(state),
        stores=await _stores(request),
        orders=await _orders(request),
        received=_received(state),
        sent=_sent(state),
    )


def _new_store(fields: dict[str, str]) -> Response:
    """The only time that they are shown, with the names of the admin panel."""
    rows = "".join(
        f"<dt>{escape(name)}</dt><dd><code>{escape(value)}</code></dd>"
        for name, value in fields.items()
    )
    return _render("store", 201, fields=rows)


@router.post("/page/stores")
async def create_store(request: Request) -> Response:
    form = await _form(request)
    try:
        # Both are checked before creating anything.
        url = form.pop("url", "")
        webhook = control.NewWebhook(url=url) if url and form.get("channel") != "rappi" else None
        store = await control.create_store(request, control.NewStore.model_validate(form))
        fields = {
            "Canal": CHANNELS[store["channel"]],
            "Ambiente": "Prueba",
            "País de la cuenta": store["country"],
            **({"Cadena": store["chain_id"]} if store["chain_id"] else {}),
            "Local": store["store_id"],
            "Usuario de la integración": store["client_id"],
            "Clave de la integración": store["client_secret"],
        }
        if webhook:
            secret = await control.set_webhook(request, store["store_id"], webhook)
            fields["Clave de los avisos"] = secret["secret"]
    except ValidationError as exc:
        return _problem(exc, "")
    return _new_store(fields)


@router.post("/page/webhook")
async def set_webhook(request: Request) -> Response:
    form = await _form(request)
    try:
        body = control.NewWebhook(url=form.get("url", ""))
        store_id = form.get("store_id", "")
        secret = await control.set_webhook(request, store_id, body)
    except (ValidationError, HTTPException) as exc:
        return _problem(exc, "")
    return _new_store({"Local": store_id, "Clave de los avisos": secret["secret"]})


@router.post("/page/orders")
async def create_order(request: Request) -> Response:
    form = await _form(request)
    channel, _, store_id = form.get("store", "").partition(":")
    values: dict[str, Any] = {
        "channel": channel,
        "store_id": store_id,
        "delivery_by": form.get("delivery_by", "channel"),
        "comment": form.get("comment", ""),
        "cash": "cash" in form,
    }
    if minutes := form.get("scheduled_in_minutes"):
        values["scheduled_in_minutes"] = minutes
    if name := form.get("product"):
        values["items"] = [
            {"name": name, "price": form.get("price"), "quantity": form.get("quantity", "1")}
        ]
    try:
        await control.create_order(request, control.NewOrder.model_validate(values))
    except (ValidationError, HTTPException) as exc:
        return _problem(exc, "apagado")
    return _back(place="#pedidos")


@router.post("/page/advance")
async def advance_order(request: Request) -> Response:
    form = await _form(request)
    try:
        step = control.Step.model_validate({"step": form.get("step")})
        channel: Any = form.get("channel")
        await control.advance_order(request, channel, form.get("order_id", ""), step)
    except ValidationError as exc:
        return _problem(exc, "")
    except HTTPException:
        return _back("pedido")
    return _back(place="#pedidos")


@router.post("/page/failures")
async def start_failure(request: Request) -> Response:
    form = await _form(request)
    if form.get("kind") == "credentials":
        form.pop("times", None)
    if form.get("kind") != "delay":
        form.pop("seconds", None)
    try:
        await control.start_failure(request, control.NewFailure.model_validate(form))
    except (ValidationError, HTTPException) as exc:
        return _problem(exc, "")
    return _back(place="#fallas")


@router.post("/page/failures/stop")
async def stop_failure(request: Request) -> Response:
    form = await _form(request)
    channel: Any = form.get("channel")
    kind: Any = form.get("kind")
    await control.stop_failure(request, channel, kind)
    return _back(place="#fallas")
