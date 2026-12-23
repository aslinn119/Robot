"""Explicit static-asset allowlist. No credentials or runtime files are served."""
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[2] / 'web' / 'console'
ROUTES = {
    '/console/': ('index.html', 'text/html; charset=utf-8'),
    '/console/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/console/app.mjs': ('app.mjs', 'text/javascript; charset=utf-8'),
    '/console/v2.mjs': ('v2.mjs', 'text/javascript; charset=utf-8'),
    '/console/model.mjs': ('model.mjs', 'text/javascript; charset=utf-8'),
}
CSP = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"


def asset(path):
    entry = ROUTES.get(path)
    if entry is None:
        return None
    name, mime = entry
    return (ASSETS / name).read_bytes(), mime
