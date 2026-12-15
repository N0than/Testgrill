import os, re, tempfile
import pytest

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.fixture()
def client(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setenv("BILAN_DB", os.path.join(d, "t.db"))
    import importlib, app.db, app.main
    importlib.reload(app.db); importlib.reload(app.main)
    from fastapi.testclient import TestClient
    with TestClient(app.main.app) as c:
        yield c


def _f(nom):
    return open(os.path.join(FIX, nom), "rb")


def test_parcours_complet(client):
    r = client.post("/campagnes", data={"nom": "APRIL MOTO 2026", "annonceur": "APRIL", "annee": 2026, "seuil": 5},
                    files={"propale": ("propale.xlsx", _f("propale_april_moto.xlsx"))})
    assert r.status_code == 200 and "Déposez un bilan" in r.text
    r = client.post("/campagnes/1/bilans", files={"fichier": ("bilan.xlsx", _f("bilan_april_moto.xlsx"))})
    # Cibles rapprochées automatiquement, y compris « FRDA <50 » -> « Femmes RDA 15-49 »
    assert "Correspondance des cibles" not in r.text and "ignorées" not in r.text
    r = client.post("/campagnes/1/correspondance", data={
        "cible::Hommes 25-49": "Hommes 25-49c", "cible::Hommes 35-59": "Hommes 35-59",
        "cible::Ensemble 25-49": "Ensemble 25-49", "cible::FRDA <50": "Femmes RDA 15-49"})
    assert "Détail par cible" in r.text and "Diagnostic des écarts" in r.text and "SPORT 6" in r.text
    client.post("/referentiels", data={"univers::Hommes 35-59": "8500"})
    r = client.get("/campagnes/1")
    assert "22 7" in r.text or "21 3" in r.text  # contacts calculés (milliers)
    client.post("/bilans/1/commentaire", data={"texte": "Campagne au-dessus des objectifs."})
    r = client.get("/bilans/1/pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    r = client.get("/")
    assert "APRIL MOTO 2026" in r.text and "Dans l'objectif" in r.text


def test_fichier_invalide(client):
    client.post("/campagnes", data={"nom": "X", "annee": 2026})
    r = client.post("/campagnes/1/bilans", files={"fichier": ("p.xlsx", _f("propale_april_moto.xlsx"))})
    assert r.status_code == 400 and "Global" in r.text


def test_colonne_decalee(tmp_path):
    """Un décalage d'une colonne dans le bilan ne change pas la lecture."""
    import openpyxl
    from app.parsers import parse_bilan
    src = openpyxl.load_workbook(os.path.join(FIX, "bilan_april_moto.xlsx"), data_only=True)
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for ws in src.worksheets:
        out = wb.create_sheet(ws.title)
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None:  # à partir de la colonne L, tout est décalé d'une colonne
                    out.cell(c.row, c.column + (1 if ws.title == "Global" and c.column >= 12 else 0), c.value)
    p = tmp_path / "decale.xlsx"; wb.save(p)
    a, b = parse_bilan(os.path.join(FIX, "bilan_april_moto.xlsx")), parse_bilan(p)
    for cible in a["cibles"]:
        assert a["global"]["cibles"][cible] == pytest.approx(b["global"]["cibles"][cible])
    for wa, wb_ in zip(a["semaines"], b["semaines"], strict=True):
        for cible in a["cibles"]:
            assert wa["cibles"][cible] == pytest.approx(wb_["cibles"][cible])


def test_mot_de_passe(monkeypatch):
    monkeypatch.setenv("APP_MOT_DE_PASSE", "secret")
    monkeypatch.setenv("BILAN_DB", os.path.join(tempfile.mkdtemp(), "t.db"))
    import importlib, app.db, app.main
    importlib.reload(app.db); importlib.reload(app.main)
    from fastapi.testclient import TestClient
    with TestClient(app.main.app) as c:
        assert c.get("/").status_code == 401
        assert c.get("/", auth=("regie", "faux")).status_code == 401
        assert c.get("/", auth=("regie", "secret")).status_code == 200
        assert c.get("/sante").status_code == 200
    monkeypatch.delenv("APP_MOT_DE_PASSE")
    importlib.reload(app.main)


def test_import_rapide(client):
    r = client.post("/import-rapide", files={"propale": ("p.xlsx", _f("propale_april_moto.xlsx")),
                                             "bilan": ("b.xlsx", _f("bilan_april_moto.xlsx"))})
    assert r.status_code == 200
    assert "APRIL MOTO 2026" in r.text and "APRIL ASSURANCES" in r.text
    assert "Détail par cible" in r.text and "Correspondance des cibles" not in r.text  # tout est reconnu
    assert "Femmes RDA 15-49" in r.text
    # Un second dépôt pour la même campagne s'ajoute à l'historique
    client.post("/import-rapide", files={"propale": ("p.xlsx", _f("propale_april_moto.xlsx")),
                                         "bilan": ("b.xlsx", _f("bilan_april_moto.xlsx"))})
    import app.db
    camp = app.db.campagne(1)
    assert len(camp["bilans"]) == 2 and app.db.campagne(2) is None


def test_cible_absente_ignoree(client, tmp_path):
    """« FRDA <50 » est ignorée sans bloquer quand le bilan ne contient pas de cible Femmes RDA."""
    import openpyxl
    src = openpyxl.load_workbook(os.path.join(FIX, "bilan_april_moto.xlsx"), data_only=True)
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for ws in src.worksheets:
        out = wb.create_sheet(ws.title)
        for row in ws.iter_rows():
            for c in row:
                # Onglet Global : on supprime le bloc de la 4e cible (colonnes Y à AC)
                if c.value is not None and not (ws.title == "Global" and c.column >= 25):
                    out.cell(c.row, c.column, c.value)
    p = tmp_path / "sans_frda.xlsx"; wb.save(p)
    r = client.post("/import-rapide", files={"propale": ("p.xlsx", _f("propale_april_moto.xlsx")),
                                             "bilan": ("b.xlsx", open(p, "rb"))})
    assert r.status_code == 200
    assert "Détail par cible" in r.text and "Correspondance des cibles" not in r.text
    assert "ignorées : FRDA &lt;50" in r.text
    assert "Hommes 35-59" in r.text


def test_apercu_proposition(client):
    r = client.post("/import-rapide", files={"propale": ("p.xlsx", _f("propale_april_moto.xlsx")),
                                             "bilan": ("b.xlsx", _f("bilan_april_moto.xlsx"))})
    assert "Proposition comprise" in r.text and "Lecture sans anomalie" in r.text
    assert "une ligne par semaine" in r.text and "198,5" in r.text


def test_proposition_sans_nom_emission(client, tmp_path):
    """Format large sans émission : l'analyse reste juste (pas tout en hors plan)."""
    import openpyxl
    from app.parsers import parse_propale
    ref = parse_propale(os.path.join(FIX, "propale_april_moto.xlsx"))
    grp = {(l["cible"], l["semaine"]): l["grp"] for l in ref["lignes"]}
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["Cible"] + [f"Sem {w}" for w in range(1, 53)])
    for c in ref["resume"]:
        ws.append([c] + [grp[(c, w)] for w in range(1, 53)])
    p = tmp_path / "large.xlsx"; wb.save(p)
    r = client.post("/import-rapide", files={"propale": ("p.xlsx", open(p, "rb")),
                                             "bilan": ("b.xlsx", _f("bilan_april_moto.xlsx"))})
    assert r.status_code == 200 and "Détail par cible" in r.text
    assert "138,7" in r.text  # même projection Hommes 25-49 qu'avec la proposition d'origine
