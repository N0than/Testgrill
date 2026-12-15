"""Point d'entrée Vercel : expose l'application FastAPI.

vercel.json réécrit toutes les adresses vers cette fonction en ajoutant le chemin
d'origine dans le paramètre « __chemin » ; on le remet en place avant FastAPI.
"""
import os
import sys
from urllib.parse import parse_qsl, urlencode

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.main import app as _app  # noqa: E402


async def app(scope, receive, send):
    if scope["type"] in ("http", "websocket"):
        params = parse_qsl(scope.get("query_string", b"").decode(), keep_blank_values=True)
        chemin = next((v for k, v in params if k == "__chemin"), None)
        if chemin is not None:
            chemin = "/" + chemin.lstrip("/")
            reste = urlencode([(k, v) for k, v in params if k != "__chemin"])
            scope = {**scope, "path": chemin, "raw_path": chemin.encode(), "query_string": reste.encode()}
        elif scope.get("path", "").startswith("/api/index"):
            p = scope["path"][len("/api/index"):] or "/"
            scope = {**scope, "path": p, "raw_path": p.encode()}
    await _app(scope, receive, send)
