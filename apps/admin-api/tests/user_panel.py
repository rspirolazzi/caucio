"""Routes of the merchant application, called as Medusa would."""

from __future__ import annotations

import json

from tests.node_helpers import run_medusa

ORIGIN = "http://app.localhost"


def run_panel(url: str, body: str, **environment: str):
    """`call(handler, options)` answers with the status, the body and the headers.

    `person(role, more)` creates a user, and `login(id, client)` opens a session for it.
    """
    return run_medusa(
        f"""
const pool = database(process.env.DATABASE_URL);
const sessions = await load("lib/panel-session.ts");
const routes = await load("lib/panel-routes.ts");
const ORIGIN = {json.dumps(ORIGIN)};
const call = async (handler, {{ method = "GET", headers = {{}}, body, params = {{}}, query = {{}} }} = {{}}) => {{
  const out = {{ status: 200, body: null, headers: {{}} }};
  const res = {{
    status(code) {{ out.status = code; return res; }}, json(value) {{ out.body = value; return res; }},
    end() {{ return res; }}, send(value) {{ out.body = value; return res; }},
    getHeader(name) {{ return out.headers[name]; }}, setHeader(name, value) {{ out.headers[name] = value; return res; }},
  }};
  await handler({{ method, headers, body, params, query }}, res);
  return out;
}};
let people = 0;
const person = async (role, {{ temporary = false }} = {{}}) => (await pool.query(
  `INSERT INTO panel_user (email, role, password_hash, must_change_password) VALUES ($1, $2, 'x', $3) RETURNING id`,
  [`person-${{++people}}@x.test`, role, temporary])).rows[0].id;
const login = (id, client = "web") => sessions.openSession(pool, id, client);
const bearer = (token) => ({{ authorization: `Bearer ${{token}}` }});
const cookie = (token, origin = ORIGIN) => ({{ cookie: `caucio_panel_session=${{token}}`, ...(origin && {{ origin }}) }});
// A search goes in a header, as the application sends it.
const asking = (token, {{ q, ...query }} = {{}}) => ({{ query, headers: {{ ...bearer(token),
  ...(q !== undefined && {{ "x-search": typeof q === "string" ? encodeURIComponent(q) : q }}) }} }});
const code = ({{ status, body }}) => [status, body?.code ?? null];
{body}
""",
        {
            "DATABASE_URL": url, "MEDUSA_INTERNAL_TOKEN": "internal",
            "USER_PANEL_BASE_URL": f"{ORIGIN}/", "TENANT_SLUG": "demo", **environment,
        },
    )
