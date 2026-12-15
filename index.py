"""Point d'entrée Vercel (détection automatique de FastAPI : fichier index.py à la racine).

Le paramètre « __debug » affiche le chemin reçu, pour le diagnostic.
"""
import os
import sys
from urllib.parse import parse_qsl, urlencode

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.main import app as _app  # noqa: E402


async def app(scope, receive, send):
    if scope["type"] == "http" and b"__debug" in scope.get("query_string", b""):
        import json
        info = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in scope.items()
                if k in ("path", "raw_path", "root_path", "query_string", "type")}
        corps = json.dumps(info).encode()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": corps})
        return
    if scope["type"] in ("http", "websocket"):
        params = parse_qsl(scope.get("query_string", b"").decode(), keep_blank_values=True)
        chemin = next((v for k, v in params if k == "__chemin"), None)
        if chemin is not None:
            chemin = "/" + chemin.lstrip("/")
            reste = urlencode([(k, v) for k, v in params if k != "__chemin"])
            scope = {**scope, "path": chemin, "raw_path": chemin.encode(), "query_string": reste.encode()}
        else:
            for prefixe in ("/api/index.py", "/api/index", "/index.py"):
                if scope.get("path", "").startswith(prefixe):
                    p = scope["path"][len(prefixe):] or "/"
                    scope = {**scope, "path": p, "raw_path": p.encode()}
                    break
    await _app(scope, receive, send)
