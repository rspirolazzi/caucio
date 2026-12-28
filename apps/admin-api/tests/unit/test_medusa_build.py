"""Settings of the Medusa project that stopped its container from starting."""

from __future__ import annotations

import json
import re

from tests.node_helpers import ROOT

MEDUSA = ROOT / "apps" / "medusa-tenant"


def test_every_mikro_orm_package_has_the_version_that_medusa_needs() -> None:
    # Two copies of MikroORM do not recognize each other's classes and migrations fail.
    packages = json.loads((MEDUSA / "package-lock.json").read_text("utf-8"))["packages"]
    installed = {
        info["version"] for path, info in packages.items()
        if re.search(r"node_modules/@mikro-orm/[^/]+$", path)
    }
    required = {
        version
        for name, version in packages["node_modules/@medusajs/deps"]["dependencies"].items()
        if name.startswith("@mikro-orm/")
    }
    assert installed == required and len(required) == 1


def test_the_build_goes_to_the_folder_that_the_image_copies() -> None:
    options = json.loads((MEDUSA / "tsconfig.json").read_text("utf-8"))["compilerOptions"]
    dockerfile = (MEDUSA / "Dockerfile").read_text("utf-8")
    assert "outDir" not in options
    assert "/app/.medusa/server ./" in dockerfile


def test_the_container_runs_the_migrations_of_the_project() -> None:
    command = (MEDUSA / "Dockerfile").read_text("utf-8").split("CMD", 1)[1]
    assert command.index("db:migrate") < command.index("migrate.js") < command.index("medusa start")
    assert (MEDUSA / "src" / "scripts" / "migrate.ts").exists()
