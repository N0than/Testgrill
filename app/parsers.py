"""Lecture des fichiers Excel : proposition commerciale et bilan Médiamétrie/Kantar.

Les colonnes sont repérées par leur en-tête, jamais par leur position, pour
absorber les décalages de colonnes du bilan.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

import openpyxl


class ImportErreur(ValueError):
    """Fichier non conforme : message destiné à l'utilisateur."""


def _norm(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _num(v: Any) -> float:
    if v in (None, ""):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ".").replace(" ", ""))
    except ValueError:
        return 0.0


def _rows(ws) -> list[list[Any]]:
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _parse_d(s: str) -> date:
    d, m, y = s.split("/")
    y = int(y)
    return date(2000 + y if y < 100 else y, int(m), int(d))


def parse_periode(txt: Any) -> tuple[date, date] | None:
    m = re.search(r"du\s+(\d{1,2}/\d{1,2}/\d{2,4})\s+au\s+(\d{1,2}/\d{1,2}/\d{2,4})", str(txt or ""))
    if not m:
        return None
    return _parse_d(m.group(1)), _parse_d(m.group(2))


# ---------------------------------------------------------------- proposition

def parse_propale(path) -> dict:
    """Retourne {"titre", "emissions": [...], "lignes": [{cible, semaine, emission, grp}]}."""
    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        rows = _rows(ws)
        for i, r in enumerate(rows):
            n = [_norm(c) for c in r]
            if "cibles" in n and "semaines" in n:
                return _parse_propale_feuille(rows, i, n)
    raise ImportErreur("Proposition : en-têtes « Cibles » et « Semaines » introuvables.")


def _parse_propale_feuille(rows, i_head, n) -> dict:
    c_cible, c_sem = n.index("cibles"), n.index("semaines")
    head = rows[i_head]
    emissions = {j: str(v).strip() for j, v in enumerate(head)
                 if j not in (c_cible, c_sem) and str(v or "").strip()}
    if not emissions:
        raise ImportErreur("Proposition : aucune colonne d'émission après « Semaines ».")
    titre = next((str(c) for r in rows[:i_head] for c in r if str(c or "").strip()), "")
    lignes = []
    for r in rows[i_head + 1:]:
        cible = str(r[c_cible] or "").strip()
        if not cible or r[c_sem] in (None, ""):
            continue
        sem = int(_num(r[c_sem]))
        for j, em in emissions.items():
            lignes.append({"cible": cible, "semaine": sem, "emission": em, "grp": _num(r[j])})
    if not lignes:
        raise ImportErreur("Proposition : aucune ligne de GRP vendus.")
    return {"titre": titre, "emissions": list(emissions.values()), "lignes": lignes}


# ---------------------------------------------------------------- bilan

SECTIONS = {
    "performances globales": "global",
    "performances par semaine": "semaines",
    "performances par chaîne": "chaines",
    "performances par chaine": "chaines",
    "performances par programme": "programmes",
}

# en-tête du fichier -> clé interne (par cible)
COLS_CIBLE = {
    "grp ba": "grp_ba", "grp bb": "grp_bb", "grp total": "grp", "grp cumulé": "grp_cum",
    "couv 1+": "couv", "couv 1+ cumulée": "couv", "répétition": "rep",
}
COLS_COMMUNES = {"période": "periode", "nb ba": "nb_ba", "nb bb": "nb_bb", "nb total": "nb"}


def parse_bilan(path) -> dict:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = next((w for w in wb.worksheets if _norm(w.title) == "global"), None)
    if ws is None:
        raise ImportErreur("Bilan : onglet « Global » introuvable.")
    rows = _rows(ws)
    res = _parse_global(rows)
    res.update(_parse_mentions([c for w in wb.worksheets for r in _rows(w) for c in r]))
    det = next((w for w in wb.worksheets if "détail" in _norm(w.title) or "detail" in _norm(w.title)), None)
    res["insertions"] = _parse_detail(_rows(det), res["cibles"]) if det else []
    res["annonceur"] = _parse_annonceur(wb)
    return res


def _parse_annonceur(wb) -> str:
    """Annonceur tiré de l'onglet « Produits sélectionnés », s'il existe."""
    for ws in wb.worksheets:
        if "produit" not in _norm(ws.title):
            continue
        rows = _rows(ws)
        for i, r in enumerate(rows):
            n = [_norm(c) for c in r]
            if "annonceur" in n:
                j = n.index("annonceur")
                for r2 in rows[i + 1:]:
                    if j < len(r2) and str(r2[j] or "").strip():
                        return str(r2[j]).strip()
    return ""


def nom_campagne(titre: str) -> str:
    """« Performances Sponsoring Bilan APRIL MOTO - 2026 Global » -> « APRIL MOTO 2026 »."""
    t = re.sub(r"(?i)performances?|sponsoring|bilan|global|inter(médiaire)?", " ", titre or "")
    t = re.sub(r"\s*-\s*", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _parse_global(rows) -> dict:
    # Ligne des cibles = ligne juste avant l'en-tête « Performances globales »
    i_glob = next((i for i, r in enumerate(rows) if r and _norm(r[0]) == "performances globales"), None)
    if i_glob is None:
        raise ImportErreur("Bilan : section « Performances globales » introuvable.")
    i_cib = next((i for i in range(i_glob - 1, -1, -1) if any(str(c or "").strip() for c in rows[i])), None)
    cib_row = rows[i_cib]
    starts = [(j, str(v).strip()) for j, v in enumerate(cib_row) if str(v or "").strip()]
    if not starts:
        raise ImportErreur("Bilan : ligne des cibles introuvable.")
    blocs = []  # (cible, col_debut, col_fin_exclue)
    for k, (j, nom) in enumerate(starts):
        fin = starts[k + 1][0] if k + 1 < len(starts) else 10 ** 6
        blocs.append((nom, j, fin))
    premiere = starts[0][0]

    sections: dict[str, list] = {}
    i = 0
    while i < len(rows):
        r = rows[i]
        key = SECTIONS.get(_norm(r[0]) if r else "")
        if not key:
            i += 1
            continue
        head = [_norm(c) for c in r]
        communes = {COLS_COMMUNES[h]: j for j, h in enumerate(head) if h in COLS_COMMUNES and j < premiere}
        par_cible = {}
        for nom, d, f in blocs:
            par_cible[nom] = {COLS_CIBLE[h]: j for j, h in enumerate(head) if d <= j < f and h in COLS_CIBLE}
        manque = [h for h in ("periode", "nb") if h not in communes]
        if manque:
            raise ImportErreur(f"Bilan : colonnes manquantes dans « {r[0]} » : {', '.join(manque)}.")
        for nom, cols in par_cible.items():
            if "grp" not in cols and "grp_cum" not in cols:
                raise ImportErreur(f"Bilan : colonne GRP introuvable pour la cible « {nom} » dans « {r[0]} ».")
        lignes = []
        i += 1
        while i < len(rows) and rows[i] and str(rows[i][0] or "").strip() and _norm(rows[i][0]) not in SECTIONS:
            row = rows[i]
            lig = {"libelle": str(row[0]).strip()}
            for k2, j in communes.items():
                lig[k2] = row[j] if k2 == "periode" else _num(row[j])
            p = parse_periode(lig.get("periode"))
            lig["debut"], lig["fin"] = (p[0].isoformat(), p[1].isoformat()) if p else (None, None)
            lig["cibles"] = {nom: {k2: _num(row[j]) for k2, j in cols.items()} for nom, cols in par_cible.items()}
            for v in lig["cibles"].values():
                if "grp" not in v:
                    v["grp"] = v.get("grp_ba", 0) + v.get("grp_bb", 0)
            lignes.append(lig)
            i += 1
        sections[key] = lignes

    for s in ("global", "semaines"):
        if not sections.get(s):
            raise ImportErreur(f"Bilan : section « {s} » vide ou introuvable.")
    for w in sections["semaines"]:
        if w["fin"]:
            y, wk, _ = date.fromisoformat(w["fin"]).isocalendar()
            w["iso"] = f"{y}-S{wk:02d}"
    return {
        "titre": next((str(c) for r in rows[:i_cib] for c in r if str(c or "").strip()), ""),
        "cibles": [b[0] for b in blocs],
        "global": sections["global"][0],
        "semaines": sections["semaines"],
        "chaines": sections.get("chaines", []),
        "programmes": sections.get("programmes", []),
    }


def _parse_mentions(cells) -> dict:
    out = {"date_insertions": None, "date_consolidation": None, "sources": None}
    for c in cells:
        s = str(c or "")
        m = re.search(r"Insertions.*jusqu'au\s+(\d{1,2}/\d{1,2}/\d{2,4})", s)
        if m and not out["date_insertions"]:
            out["date_insertions"] = _parse_d(m.group(1)).isoformat()
        m = re.search(r"Audiences consolidées jusqu'au\s+(\d{1,2}/\d{1,2}/\d{2,4})", s)
        if m and not out["date_consolidation"]:
            out["date_consolidation"] = _parse_d(m.group(1)).isoformat()
        if s.startswith("Sources") and not out["sources"]:
            out["sources"] = s
    return out


def _parse_detail(rows, cibles) -> list[dict]:
    if not rows:
        return []
    head = [_norm(c) for c in rows[0]]
    idx = {h: j for j, h in enumerate(head)}
    need = ["date", "chaîne", "type", "programme"]
    if any(n not in idx for n in need):
        return []
    grp_cols = {c: idx.get(_norm(f"Grp - {c}")) for c in cibles}
    out = []
    for r in rows[1:]:
        d = r[idx["date"]]
        if not isinstance(d, (datetime, date)):
            continue
        d = d.date() if isinstance(d, datetime) else d
        y, wk, _ = d.isocalendar()
        out.append({
            "date": d.isoformat(), "iso": f"{y}-S{wk:02d}",
            "heure": str(r[idx["heure"]]) if "heure" in idx else "",
            "chaine": str(r[idx["chaîne"]] or ""), "type": str(r[idx["type"]] or ""),
            "programme": str(r[idx["programme"]] or ""),
            "grp": {c: _num(r[j]) if j is not None else 0.0 for c, j in grp_cols.items()},
        })
    return out
