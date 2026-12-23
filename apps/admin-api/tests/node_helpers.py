from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to execute the n8n/Medusa TypeScript tests")
    return node


def run_node_json(script: str, *, extra_args: list[str] | None = None) -> Any:
    result = subprocess.run(
        [_node(), *(extra_args or []), "-e", script],
        capture_output=True,
        text=True,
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
    for key, value in (replacements or {}).items():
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
