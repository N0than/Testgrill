"""Le lecteur de proposition doit comprendre des présentations différentes des mêmes GRP."""
import os
from datetime import date

import openpyxl
import pytest

from app.parsers import ImportErreur, parse_propale

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
REF = parse_propale(os.path.join(FIX, "propale_april_moto.xlsx"))
CIBLES = list(REF["resume"])
GRP = {(l["cible"], l["semaine"]): l["grp"] for l in REF["lignes"]}


def _totaux(res):
    t = {}
    for l in res["lignes"]:
        t[l["cible"]] = t.get(l["cible"], 0) + l["grp"]
    return t


def _verifier(res):
    t = _totaux(res)
    assert set(t) == set(CIBLES)
    for c in CIBLES:
        assert t[c] == pytest.approx(REF["resume"][c]["total"], abs=0.01)


def _enregistrer(wb, tmp_path, nom):
    p = tmp_path / nom
    wb.save(p)
    return p


def test_format_large_semaines_en_colonnes(tmp_path):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Plan"
    ws.append(["PROPOSITION PARRAINAGE APRIL MOTO 2026"]); ws.append([])
    ws.append(["Cible"] + [f"S{w}" for w in range(1, 53)] + ["Total"])
    for c in CIBLES:
        ws.append([c] + [GRP[(c, w)] for w in range(1, 53)] + [sum(GRP[(c, w)] for w in range(1, 53))])
    ws.append(["TOTAL"] + [1000] * 52)
    res = parse_propale(_enregistrer(wb, tmp_path, "large.xlsx"))
    assert res["format"] == "une colonne par semaine"
    _verifier(res)


def test_format_long_synonymes_texte_et_cellules_fusionnees(tmp_path):
    wb = openpyxl.Workbook(); ws0 = wb.active; ws0.title = "Conditions"
    ws0.append(["Conditions générales de vente"]); ws0.append(["Paiement à 30 jours"])
    ws = wb.create_sheet("GRP")
    ws.append(["Offre parrainage"]); ws.append(["Cible d'achat", "Sem.", "GRP TURBO", "Coût €"])
    for c in CIBLES:
        for w in range(1, 53):
            # cible écrite seulement sur la 1re ligne du bloc ; nombres en texte avec virgule
            ws.append([c if w == 1 else None, f"S{w:02d}", f"{GRP[(c, w)]:.7f}".replace(".", ","), 1234])
        ws.append(["Total " + c, None, "999"])
    res = parse_propale(_enregistrer(wb, tmp_path, "long.xlsx"))
    assert res["onglet"] == "GRP" and res["emissions"] == ["GRP TURBO"]
    _verifier(res)


def test_semaines_en_dates_et_colonne_programme(tmp_path):
    wb = openpyxl.Workbook(); ws = wb.active
    lundis = [date.fromisocalendar(2026, w, 1) for w in range(1, 53)]
    ws.append(["Programme", "Target"] + lundis)
    for c in CIBLES:
        ws.append(["TURBO", c] + [GRP[(c, w)] for w in range(1, 53)])
    res = parse_propale(_enregistrer(wb, tmp_path, "dates.xlsx"))
    assert res["emissions"] == ["TURBO"]
    assert {l["annee"] for l in res["lignes"]} == {2026}
    _verifier(res)


def test_avertissements(tmp_path):
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["Cibles", "Semaines", "TURBO"])
    for w in range(1, 11):
        if w not in (4, 5):
            ws.append(["Hommes 25-49", w, 2.0])
    ws.append(["Hommes 25-49", 11, "n.c."])
    res = parse_propale(_enregistrer(wb, tmp_path, "trous.xlsx"))
    texte = " ".join(res["avertissements"])
    assert "S4, S5" in texte and "non numériques" in texte


def test_fichier_sans_tableau(tmp_path):
    wb = openpyxl.Workbook(); wb.active.append(["Bonjour"])
    with pytest.raises(ImportErreur):
        parse_propale(_enregistrer(wb, tmp_path, "vide.xlsx"))
