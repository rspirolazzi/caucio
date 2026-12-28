from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
TS_LOADER = Path(__file__).with_name("ts_loader.mjs")


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to execute the n8n/Medusa TypeScript tests")
    return node


def run_node_json(script: str, *, extra_args: list[str] | None = None) -> Any:
    args = [_node(), *(extra_args or [])]
    if "--import" not in args and TS_LOADER.exists():
        args.extend(["--import", TS_LOADER.as_uri()])
    args.extend(["-e", script])
    result = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout.strip().splitlines()[-1])


def run_workflow_node(
    template: Path,
    node_name: str,
    payload: dict[str, Any],
    *,
    replacements: dict[str, str] | None = None,
) -> Any:
    text = template.read_text(encoding="utf-8")
    resolved = {
        "status_map": json.dumps(
            {
                "created": "CREATED",
                "in_preparation": "IN_PREPARATION",
                "ready": "READY",
                "in_transit": "IN_TRANSIT",
                "delivered": "DELIVERED",
                "cancelled": "CANCELLED",
                "failed": "FAILED",
            }
        ),
        "mapping_version": "test-v1",
        **(replacements or {}),
    }
    for key, value in resolved.items():
        text = text.replace(f"__{key.upper()}__", json.dumps(value)[1:-1])
    workflow = json.loads(text)
    node = next(item for item in workflow["nodes"] if item["name"] == node_name)
    script = (
        "const node = "
        + json.dumps(node)
        + ";\nconst $json = "
        + json.dumps(payload)
        + ";\nconst fn = new Function('$json', node.parameters.jsCode);\n"
        + "console.log(JSON.stringify(fn($json)));\n"
    )
    return run_node_json(script)


def template_path(channel: str = "rappi") -> Path:
    return ROOT / "automation" / "n8n" / "templates" / f"{channel}.json"


MEDUSA_SRC = ROOT / "apps" / "medusa-tenant" / "src"


def run_medusa(script: str, environment: dict[str, str] | None = None) -> Any:
    """Run a script that prints one JSON value with `emit(value)`. `load(path)` imports
    a module of the tenant application and `database(url)` opens a pool."""
    prelude = f"""
import {{ createRequire }} from "node:module";
const {{ Pool }} = createRequire({json.dumps(MEDUSA_SRC.as_uri() + "/")})("pg");
const database = (connectionString) => new Pool({{ connectionString }});
const load = (path) => import(new URL(path, {json.dumps(MEDUSA_SRC.as_uri() + "/")}).href);
const emit = (value) =>
  process.stdout.write("\\n@@" + JSON.stringify(value) + "\\n", () => process.exit(0));
"""
    result = subprocess.run(
        [_node(), "--experimental-strip-types", "--input-type=module", "--import",
         TS_LOADER.as_uri(), "-e", prelude + script],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
        env={**os.environ, **(environment or {})},
    )
    assert result.returncode == 0, result.stderr
    output = [line for line in result.stdout.splitlines() if line.startswith("@@")]
    assert output, result.stdout + result.stderr
    return json.loads(output[-1][2:])
