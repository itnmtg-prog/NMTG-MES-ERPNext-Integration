"""
Demo 2 - ASGI entry point.

FastAPI is the application. The existing Flask app is mounted inside it,
so every page that has not been migrated yet is served exactly as before.

Migrated routers are declared ABOVE the mount and win on path match.
When the last module moves, the mount and the Flask import are deleted
and nothing else changes.

Run:
    uvicorn asgi:api --host 0.0.0.0 --port 5000
"""

from a2wsgi import WSGIMiddleware
from fastapi import FastAPI

from app import app as flask_app

api = FastAPI(
    title="NMTG JMS",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)


# ------------------------------------------------------------------
# MIGRATED ROUTERS
# Declared before the mount so FastAPI answers them first.
# ------------------------------------------------------------------

from routers._probe import router as _probe_router
api.include_router(_probe_router)

from routers.oee_summary import router as oee_summary_router
api.include_router(oee_summary_router)


# ------------------------------------------------------------------
# EVERYTHING NOT YET MIGRATED
# Must stay last. A mount at "/" swallows anything declared after it.
# ------------------------------------------------------------------

api.mount("/", WSGIMiddleware(flask_app.wsgi_app))


# MIGRATION_VISIBILITY_V1
# Printed on every startup so it is always obvious which half of the
# application owns which URL. The FastAPI list grows wave by wave.
# When it covers everything, the Flask mount above is deleted.
@api.on_event("startup")
def _print_migration_status():
    owned = []

    for route in api.router.routes:
        path = getattr(route, "path", None)
        if not path or path.startswith("/api/docs"):
            continue
        if path in ("/api/openapi.json", "/docs/oauth2-redirect"):
            continue
        for method in sorted(getattr(route, "methods", []) or []):
            if method in ("HEAD", "OPTIONS"):
                continue
            owned.append(f"  {method:6} {path}")

    flask_routes = len(list(flask_app.url_map.iter_rules()))

    print("")
    print("=" * 62)
    print("  FastAPI serves:")
    for line in sorted(set(owned)):
        print(line)
    print("")
    print(f"  Flask serves: everything else  ({flask_routes} routes)")
    print("  Live list: /api/docs")
    print("=" * 62)
    print("")
