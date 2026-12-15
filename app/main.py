"""Application web : tableau de bord des bilans de parrainage TV."""
from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import charts, db
from .analysis import analyser
from .parsers import ImportErreur, nom_campagne, parse_bilan, parse_propale

ICI = os.path.dirname(__file__)
LOGOS = os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "logos")
REGIE = os.environ.get("REGIE_NOM", "Régie publicitaire")
AUTH_OBLIGATOIRE = os.environ.get("AUTH_OBLIGATOIRE", "0") == "1"

app = FastAPI(title="Bilans parrainage TV")

PREFIXES_HEBERGEUR = ("/api/index.py", "/api/index", "/index.py", "/api/main", "/api")


class CorrectionChemin:
    """Remet en place le chemin demandé quand l'hébergeur (Vercel) passe par une fonction intermédiaire.

    Fonctionne quel que soit le fichier par lequel l'application est démarrée.
    « ?__debug=1 » affiche ce qui a été reçu.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            from urllib.parse import parse_qsl, urlencode
            recu = {"path": scope.get("path"), "root_path": scope.get("root_path"),
                    "query_string": scope.get("query_string", b"").decode()}
            params = parse_qsl(recu["query_string"], keep_blank_values=True)
            chemin = next((v for k, v in params if k == "__chemin"), None)
            if chemin is None:
                chemin = scope.get("path") or "/"
                for prefixe in PREFIXES_HEBERGEUR:
                    if chemin == prefixe or chemin.startswith(prefixe + "/"):
                        chemin = chemin[len(prefixe):] or "/"
                        break
            chemin = "/" + chemin.lstrip("/")
            reste = [(k, v) for k, v in params if k not in ("__chemin", "__debug")]
            if scope["type"] == "http" and any(k == "__debug" for k, _ in params):
                corps = json.dumps({"recu": recu, "chemin_retenu": chemin}).encode()
                await send({"type": "http.response.start", "status": 200,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": corps})
                return
            scope = {**scope, "path": chemin, "raw_path": chemin.encode(), "root_path": "",
                     "query_string": urlencode(reste).encode()}
        await self.app(scope, receive, send)


MOT_DE_PASSE = os.environ.get("APP_MOT_DE_PASSE")
UTILISATEUR_APP = os.environ.get("APP_UTILISATEUR", "regie")


@app.middleware("http")
async def _protection(request: Request, call_next):
    """Mot de passe commun (authentification HTTP) quand APP_MOT_DE_PASSE est défini,
    sauf derrière l'authentification Microsoft d'Azure."""
    if MOT_DE_PASSE and request.url.path != "/sante" and not request.headers.get("X-MS-CLIENT-PRINCIPAL-NAME"):
        import base64, secrets
        ok = False
        h = request.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                u, _, p = base64.b64decode(h[6:]).decode().partition(":")
                ok = secrets.compare_digest(u, UTILISATEUR_APP) and secrets.compare_digest(p, MOT_DE_PASSE)
            except Exception:
                ok = False
        if not ok:
            return Response("Connexion requise", 401, {"WWW-Authenticate": 'Basic realm="Bilans parrainage"'})
    return await call_next(request)


@app.get("/sante")
def sante():
    return {"ok": True}
app.mount("/static", StaticFiles(directory=os.path.join(ICI, "static")), name="static")
tpl = Jinja2Templates(directory=os.path.join(ICI, "templates"))


def _nb(v, d=1):
    if v is None:
        return "—"
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",")


def _pct(v, signe=True):
    if v is None:
        return "—"
    return (f"{v:+.1%}" if signe else f"{v:.1%}").replace(".", ",")


def _date(v):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(v or ""))
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else (v or "—")


tpl.env.filters.update(nb=_nb, pct=_pct, date=_date, svg=lambda s: Markup(s))
tpl.env.globals.update(REGIE=REGIE, charts=charts)


app.add_middleware(CorrectionChemin)


@app.on_event("startup")
def _startup():
    db.init()
    os.makedirs(LOGOS, exist_ok=True)


def utilisateur(request: Request) -> str:
    """Azure App Service (authentification Microsoft intégrée) transmet l'utilisateur dans cet en-tête."""
    u = request.headers.get("X-MS-CLIENT-PRINCIPAL-NAME")
    if not u and MOT_DE_PASSE:
        u = UTILISATEUR_APP
    if not u and AUTH_OBLIGATOIRE:
        raise HTTPException(401, "Connexion requise")
    return u or os.environ.get("UTILISATEUR_DEV", "utilisateur local")


def _simple(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


ABREVIATIONS = {"frda": "femmesrda", "f": "femmes", "h": "hommes", "ens": "ensemble", "ind": "individus"}


def suggerer(cible_propale: str, cibles_bilan: list[str]) -> str | None:
    a = _simple(cible_propale)
    for abr, plein in ABREVIATIONS.items():
        if a.startswith(abr) and not a.startswith(plein):
            a = plein + a[len(abr):]
            break
    for c in cibles_bilan:
        if _simple(c) == a:
            return c
    for c in cibles_bilan:
        if _simple(c).startswith(a) or a.startswith(_simple(c)):
            return c
    # même famille de cible (lettres du début) et une seule candidate : « femmesrda50 » -> « Femmes RDA 15-49 »
    racine = re.match(r"[a-z]+", a)
    if racine:
        cands = [c for c in cibles_bilan if re.match(r"[a-z]+", _simple(c)) and
                 re.match(r"[a-z]+", _simple(c)).group(0) == racine.group(0)]
        if len(cands) == 1:
            return cands[0]
    return None


def rapprocher_automatiquement(cibles_propale, cibles_bilan) -> None:
    """Enregistre les correspondances évidentes pour les cibles encore inconnues."""
    corr = db.correspondance()
    deja = {b for p, b in corr.items() if p in cibles_propale}
    with db.connexion() as c:
        for cp in sorted(cibles_propale):
            if corr.get(cp) in cibles_bilan:
                continue
            s = suggerer(cp, [b for b in cibles_bilan if b not in deja])
            if s:
                c.execute("INSERT OR REPLACE INTO correspondance_cibles VALUES (?,?)", (cp, s))
                deja.add(s)


async def _lire_fichier(f: UploadFile, parseur):
    if not f.filename.lower().endswith((".xlsx", ".xlsm")):
        raise ImportErreur("Format attendu : fichier Excel .xlsx.")
    with tempfile.NamedTemporaryFile(suffix=".xlsx") as t:
        t.write(await f.read())
        t.flush()
        try:
            return parseur(t.name)
        except ImportErreur:
            raise
        except Exception as e:  # fichier illisible
            raise ImportErreur(f"Fichier illisible : {e}") from e


def _cibles_manquantes(camp: dict, bilan_donnees: dict) -> list[str]:
    """Cibles de la proposition qui bloquent l'analyse : aucune.

    Les correspondances évidentes sont enregistrées automatiquement ; une cible vendue absente
    du bilan (ex. « FRDA <50 » sans « Femmes RDA 15-49 ») est ignorée et signalée dans l'analyse.
    """
    cibles_p = {l["cible"] for l in camp["propale"]["donnees"]["lignes"]}
    rapprocher_automatiquement(cibles_p, bilan_donnees["cibles"])
    return []


def _analyse(camp: dict, bilan_donnees: dict) -> dict:
    corr = db.correspondance()
    cibles_p = {l["cible"] for l in camp["propale"]["donnees"]["lignes"]}
    corr = {p: b for p, b in corr.items() if p in cibles_p and b in bilan_donnees["cibles"]}
    a = analyser(camp["propale"]["donnees"], bilan_donnees, corr, db.univers(),
                 camp["annee"], camp["seuil"], camp["objectifs"])
    a["cibles_ignorees"] = sorted(c for c in cibles_p if c not in corr)
    return a


def _resume(a: dict) -> dict:
    return {"alerte": a["alerte"], "derniere_semaine": a["derniere_semaine"], "cibles": [
        {k: c[k] for k in ("cible", "vendu_total", "realise", "projection", "ecart_projection",
                           "ecart_a_date", "alerte")} for c in a["cibles"]]}


def recalculer(cid: int):
    """Met à jour les résumés stockés (accueil, historique) après un changement de paramètres."""
    camp = db.campagne(cid)
    if not camp or not camp["propale"]:
        return
    with db.connexion() as c:
        for b in camp["bilans"]:
            don = db.bilan(b["id"])["donnees"]
            res = _resume(_analyse(camp, don)) if not _cibles_manquantes(camp, don) else {}
            c.execute("UPDATE bilans SET resume=? WHERE id=?", (json.dumps(res), b["id"]))


def recalculer_tout():
    with db.connexion() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM campagnes")]
    for i in ids:
        recalculer(i)


# ------------------------------------------------------------------ pages

@app.get("/", response_class=HTMLResponse)
def accueil(request: Request):
    utilisateur(request)
    with db.connexion() as c:
        camps = [dict(r) for r in c.execute("SELECT * FROM campagnes ORDER BY id DESC")]
        for cp in camps:
            b = c.execute("SELECT resume, date_insertions FROM bilans WHERE campagne_id=? "
                          "ORDER BY date_insertions DESC, id DESC LIMIT 1", (cp["id"],)).fetchone()
            cp["resume"] = json.loads(b["resume"] or "{}") if b else {}
            cp["date_bilan"] = b["date_insertions"] if b else None
    camps.sort(key=lambda x: (not x["resume"].get("alerte"), -x["id"]))
    return tpl.TemplateResponse(request, "accueil.html", {"campagnes": camps})


@app.post("/campagnes")
async def creer_campagne(request: Request, nom: str = Form(...), annonceur: str = Form(""),
                         annee: int = Form(...), seuil: float = Form(5.0),
                         propale: UploadFile | None = File(None)):
    u = utilisateur(request)
    donnees = None
    if propale and propale.filename:
        try:
            donnees = await _lire_fichier(propale, parse_propale)
        except ImportErreur as e:
            return _erreur(request, str(e))
    with db.connexion() as c:
        cur = c.execute("INSERT INTO campagnes (nom, annonceur, annee, seuil, cree_par, cree_le) VALUES (?,?,?,?,?,?)",
                        (nom.strip(), annonceur.strip(), annee, seuil / 100, u, db.maintenant()))
        cid = cur.lastrowid
        if donnees:
            c.execute("INSERT INTO propales VALUES (?,?,?,?,?)",
                      (cid, propale.filename, json.dumps(donnees), u, db.maintenant()))
    return RedirectResponse(f"/campagnes/{cid}", 303)


def _erreur(request, msg, retour="/"):
    return tpl.TemplateResponse(request, "erreur.html", {"message": msg, "retour": retour}, status_code=400)


@app.post("/import-rapide")
async def import_rapide(request: Request, propale: UploadFile = File(...), bilan: UploadFile = File(...)):
    """Dépôt des deux fichiers : crée (ou complète) la campagne et affiche directement l'analyse."""
    u = utilisateur(request)
    try:
        p = await _lire_fichier(propale, parse_propale)
    except ImportErreur as e:
        return _erreur(request, f"Proposition commerciale : {e}")
    try:
        b = await _lire_fichier(bilan, parse_bilan)
    except ImportErreur as e:
        return _erreur(request, f"Bilan : {e}")
    nom = nom_campagne(b.get("titre", "")) or os.path.splitext(bilan.filename)[0]
    sems = [w["iso"] for w in b["semaines"] if w.get("iso")]
    annee = int(min(sems).split("-S")[0]) if sems else datetime.now().year
    with db.connexion() as c:
        r = c.execute("SELECT id FROM campagnes WHERE nom=? AND annee=?", (nom, annee)).fetchone()
        if r:  # campagne existante : nouveau bilan intermédiaire
            cid = r["id"]
        else:
            cid = c.execute("INSERT INTO campagnes (nom, annonceur, annee, seuil, cree_par, cree_le) VALUES (?,?,?,?,?,?)",
                            (nom, b.get("annonceur", ""), annee, 0.05, u, db.maintenant())).lastrowid
        c.execute("INSERT OR REPLACE INTO propales VALUES (?,?,?,?,?)",
                  (cid, propale.filename, json.dumps(p), u, db.maintenant()))
        bid = c.execute("INSERT INTO bilans (campagne_id, fichier, donnees, date_insertions, importe_par, importe_le) "
                        "VALUES (?,?,?,?,?,?)", (cid, bilan.filename, json.dumps(b),
                                                 b.get("date_insertions"), u, db.maintenant())).lastrowid
    rapprocher_automatiquement({l["cible"] for l in p["lignes"]}, b["cibles"])
    recalculer(cid)
    # Affichage direct (sans redirection) : fonctionne même si l'hébergeur ne garde pas la base entre deux requêtes.
    return voir_campagne(request, cid, bid)


@app.get("/campagnes/{cid}", response_class=HTMLResponse)
def voir_campagne(request: Request, cid: int, bilan: int | None = None):
    utilisateur(request)
    camp = db.campagne(cid)
    if not camp:
        raise HTTPException(404)
    ctx = {"camp": camp, "analyse": None, "bilan_courant": None, "a_rapprocher": []}
    if camp["propale"] and camp["bilans"]:
        bid = bilan or camp["bilans"][-1]["id"]
        b = db.bilan(bid)
        if not b or b["campagne_id"] != cid:
            raise HTTPException(404)
        ctx["bilan_courant"] = b
        manque = _cibles_manquantes(camp, b["donnees"])
        if manque:
            corr = db.correspondance()
            ctx["a_rapprocher"] = [{"propale": m, "suggestion": corr.get(m) or suggerer(m, b["donnees"]["cibles"])}
                                   for m in manque]
            ctx["cibles_bilan"] = b["donnees"]["cibles"]
        else:
            ctx["analyse"] = _analyse(camp, b["donnees"])
    return tpl.TemplateResponse(request, "campagne.html", ctx)


@app.post("/campagnes/{cid}/propale")
async def importer_propale(request: Request, cid: int, fichier: UploadFile = File(...)):
    u = utilisateur(request)
    try:
        donnees = await _lire_fichier(fichier, parse_propale)
    except ImportErreur as e:
        return _erreur(request, str(e), f"/campagnes/{cid}")
    with db.connexion() as c:
        c.execute("INSERT OR REPLACE INTO propales VALUES (?,?,?,?,?)",
                  (cid, fichier.filename, json.dumps(donnees), u, db.maintenant()))
    recalculer(cid)
    return RedirectResponse(f"/campagnes/{cid}", 303)


@app.post("/campagnes/{cid}/bilans")
async def importer_bilan(request: Request, cid: int, fichier: UploadFile = File(...)):
    u = utilisateur(request)
    if not db.campagne(cid):
        raise HTTPException(404)
    try:
        donnees = await _lire_fichier(fichier, parse_bilan)
    except ImportErreur as e:
        return _erreur(request, str(e), f"/campagnes/{cid}")
    with db.connexion() as c:
        cur = c.execute("INSERT INTO bilans (campagne_id, fichier, donnees, date_insertions, importe_par, importe_le) "
                        "VALUES (?,?,?,?,?,?)", (cid, fichier.filename, json.dumps(donnees),
                                                 donnees.get("date_insertions"), u, db.maintenant()))
        bid = cur.lastrowid
    recalculer(cid)
    return RedirectResponse(f"/campagnes/{cid}?bilan={bid}", 303)


@app.post("/campagnes/{cid}/correspondance")
async def enregistrer_correspondance(request: Request, cid: int):
    utilisateur(request)
    form = await request.form()
    with db.connexion() as c:
        for k, v in form.items():
            if k.startswith("cible::") and v:
                c.execute("INSERT OR REPLACE INTO correspondance_cibles VALUES (?,?)", (k[7:], v))
    recalculer_tout()
    return RedirectResponse(f"/campagnes/{cid}", 303)


@app.post("/campagnes/{cid}/parametres")
async def parametres(request: Request, cid: int):
    utilisateur(request)
    form = await request.form()
    obj: dict = {}
    for k, v in form.items():
        m = re.match(r"obj_(couv|rep)::(.+)", k)
        if m and str(v).strip():
            obj.setdefault(m.group(2), {})[m.group(1)] = float(str(v).replace(",", "."))
    seuil = float(str(form.get("seuil", "5")).replace(",", ".")) / 100
    with db.connexion() as c:
        c.execute("UPDATE campagnes SET seuil=?, objectifs=? WHERE id=?", (seuil, json.dumps(obj), cid))
    logo = form.get("logo")
    if logo is not None and getattr(logo, "filename", ""):
        ext = os.path.splitext(logo.filename)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".svg"):
            nom = f"annonceur-{cid}{ext}"
            os.makedirs(LOGOS, exist_ok=True)
            with open(os.path.join(LOGOS, nom), "wb") as f:
                f.write(await logo.read())
            with db.connexion() as c:
                c.execute("UPDATE campagnes SET logo_annonceur=? WHERE id=?", (nom, cid))
    recalculer(cid)
    return RedirectResponse(f"/campagnes/{cid}", 303)


@app.post("/campagnes/{cid}/supprimer")
def supprimer_campagne(request: Request, cid: int):
    utilisateur(request)
    with db.connexion() as c:
        c.execute("DELETE FROM campagnes WHERE id=?", (cid,))
    return RedirectResponse("/", 303)


@app.post("/bilans/{bid}/commentaire")
async def commentaire(request: Request, bid: int, texte: str = Form("")):
    utilisateur(request)
    with db.connexion() as c:
        c.execute("UPDATE bilans SET commentaire=? WHERE id=?", (texte.strip(), bid))
        cid = c.execute("SELECT campagne_id FROM bilans WHERE id=?", (bid,)).fetchone()[0]
    return RedirectResponse(f"/campagnes/{cid}?bilan={bid}", 303)


@app.post("/bilans/{bid}/supprimer")
def supprimer_bilan(request: Request, bid: int):
    utilisateur(request)
    with db.connexion() as c:
        r = c.execute("SELECT campagne_id FROM bilans WHERE id=?", (bid,)).fetchone()
        c.execute("DELETE FROM bilans WHERE id=?", (bid,))
    return RedirectResponse(f"/campagnes/{r[0]}" if r else "/", 303)


@app.get("/bilans/{bid}/pdf")
def pdf(request: Request, bid: int):
    utilisateur(request)
    b = db.bilan(bid)
    if not b:
        raise HTTPException(404)
    camp = db.campagne(b["campagne_id"])
    if not camp["propale"] or _cibles_manquantes(camp, b["donnees"]):
        return _erreur(request, "Complétez d'abord la proposition et la correspondance des cibles.",
                       f"/campagnes/{camp['id']}")
    a = _analyse(camp, b["donnees"])
    html = tpl.get_template("pdf.html").render(camp=camp, analyse=a, bilan=b, REGIE=REGIE, charts=charts,
                                               logo_regie=_logo_regie(), logo_annonceur=_logo_annonceur(camp))
    try:
        from weasyprint import HTML
        data = HTML(string=html, base_url=ICI).write_pdf()
    except (ImportError, OSError):
        # Hébergement sans les bibliothèques système de WeasyPrint (Vercel) :
        # on sert la page et le navigateur l'enregistre en PDF.
        impression = '<script>window.addEventListener("load",()=>window.print())</script></body>'
        return HTMLResponse(html.replace("</body>", impression))
    nom = re.sub(r"[^\w-]+", "_", f"Bilan_{camp['nom']}_{b['date_insertions'] or ''}") + ".pdf"
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{nom}"'})


def _logo_regie():
    for ext in ("svg", "png", "jpg"):
        p = os.path.join(ICI, "static", f"logo-regie.{ext}")
        if os.path.exists(p):
            return "file://" + p
    return None


def _logo_annonceur(camp):
    if camp.get("logo_annonceur"):
        p = os.path.join(LOGOS, camp["logo_annonceur"])
        if os.path.exists(p):
            return "file://" + os.path.abspath(p)
    return None


@app.get("/referentiels", response_class=HTMLResponse)
def referentiels(request: Request):
    utilisateur(request)
    with db.connexion() as c:
        cibles = set()
        for r in c.execute("SELECT donnees FROM bilans"):
            cibles.update(json.loads(r["donnees"])["cibles"])
    return tpl.TemplateResponse(request, "referentiels.html", {
        "correspondance": db.correspondance(), "univers": db.univers(),
        "cibles_bilan": sorted(cibles | set(db.correspondance().values()) | set(db.univers()))})


@app.post("/referentiels")
async def enregistrer_referentiels(request: Request):
    utilisateur(request)
    form = await request.form()
    with db.connexion() as c:
        for k, v in form.items():
            if k.startswith("univers::"):
                cible = k[9:]
                if str(v).strip():
                    c.execute("INSERT OR REPLACE INTO univers (cible_bilan, milliers) VALUES (?,?)",
                              (cible, float(str(v).replace(",", ".").replace(" ", ""))))
                else:
                    c.execute("DELETE FROM univers WHERE cible_bilan=?", (cible,))
            elif k.startswith("suppr::"):
                c.execute("DELETE FROM correspondance_cibles WHERE cible_propale=?", (k[7:],))
        if form.get("nouvelle_cible") and form.get("nouvel_univers"):
            c.execute("INSERT OR REPLACE INTO univers (cible_bilan, milliers) VALUES (?,?)",
                      (form["nouvelle_cible"].strip(), float(str(form["nouvel_univers"]).replace(",", "."))))
    recalculer_tout()
    return RedirectResponse("/referentiels", 303)
