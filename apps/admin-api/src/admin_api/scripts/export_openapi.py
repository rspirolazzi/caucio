"""Print the OpenAPI document of the API. The admin panel generates its types from it."""

from __future__ import annotations

import json
import os
import sys


def main() -> int:
    # The document does not depend on the configuration, but the application needs one to load.
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://unused@localhost/unused")
    os.environ.setdefault("AUTH_MODE", "session")
    from admin_api.main import app

    sys.stdout.buffer.write(json.dumps(app.openapi()).encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
