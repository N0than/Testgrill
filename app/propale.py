"""Lecture tolérante des propositions commerciales.

Formats reconnus, dans n'importe quel onglet :
- « long » : une ligne par cible et par semaine, une colonne de GRP par émission ;
- « large » : une ligne par cible (et éventuellement par émission), une colonne par semaine.
Les semaines peuvent être des numéros (12, S12, Sem. 12, Semaine 12, 2026-S12) ou des dates.
Les titres, lignes vides, lignes de total et cellules fusionnées (cible non répétée) sont gérés.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime
from typing import Any

import openpyxl

from .parsers import ImportErreur

MOTS_CIBLE = {"cible", "cibles", "cible d'achat", "cibles d'achat", "cible achat", "target", "targets",
              "cible commerciale", "public", "cible principale"}
MOTS_SEMAINE = {"semaine", "semaines", "sem", "sem.", "s", "n° semaine", "no semaine", "num semaine",
                "numero semaine", "week", "wk", "date", "dates", "periode", "debut semaine", "semaine du"}
MOTS_EMISSION = {"emission", "emissions", "programme", "programmes", "dispositif", "produit", "offre", "support"}
MOTS_IGNORES = ("total", "cumul", "moyenne", "%", "part", "budget", "cout", "prix", "cpm", "cgrp", "€",
                "nb ", "nombre", "couv", "repetition", "contacts", "commentaire", "remarque")


def _simple(v: Any) -> str:
    s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip(" :")


def _est(v: Any, mots: set) -> bool:
    return _simple(v) in {_simple(m) for m in mots}


def nombre(v: Any) -> float | None:
    """1.32 / "1,32" / "1 320,5" / "12 %" -> float ; texte ou vide -> None."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(" ", "").replace("\xa0", "").replace(" ", "")
    if s in ("", "-", "–", "—"):
        return None
    s = s.rstrip("%")
    if s.count(",") == 1 and s.count(".") == 0:
        s = s.replace(",", ".")
    elif s.count(",") and s.count("."):
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def semaine(v: Any) -> tuple[int | None, int] | None:
    """Reconnaît une semaine : renvoie (année ou None, numéro ISO)."""
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        y, w, _ = v.isocalendar()
        return y, w
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (None, int(v)) if float(v).is_integer() and 1 <= v <= 53 else None
    s = _simple(v)
    m = re.fullmatch(r"(\d{4})\s*[-/ ]?\s*(?:s|w|sem)\s*(\d{1,2})", s)
    if m and 1 <= int(m.group(2)) <= 53:
        return int(m.group(1)), int(m.group(2))
    m = re.fullmatch(r"(?:s|w|sem\.?|semaine|week|wk)\s*[-.n°]*\s*(\d{1,2})(?:\s*[-/]\s*(\d{2,4}))?", s)
    if m and 1 <= int(m.group(1)) <= 53:
        y = int(m.group(2)) if m.group(2) else None
        return (2000 + y if y and y < 100 else y), int(m.group(1))
    m = re.fullmatch(r"(?:du\s+)?(\d{1,2})/(\d{1,2})/(\d{2,4}).*", s)
    if m:
        y = int(m.group(3))
        try:
            d = date(2000 + y if y < 100 else y, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        iy, w, _ = d.isocalendar()
        return iy, w
    if re.fullmatch(r"\d{1,2}", s) and 1 <= int(s) <= 53:
        return None, int(s)
    return None


def _ignore(entete: Any) -> bool:
    s = _simple(entete)
    return any(m in s for m in MOTS_IGNORES)


def _ligne_total(cellules) -> bool:
    return any(_simple(c).startswith(("total", "sous-total", "sous total", "cumul")) for c in cellules if isinstance(c, str))


def parse_propale(path) -> dict:
    wb = openpyxl.load_workbook(path, data_only=True)
    candidats, erreurs = [], []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        for fn in (_format_long, _format_large):
            try:
                res = fn(rows)
            except ImportErreur as e:
                erreurs.append(f"{ws.title} : {e}")
                continue
            if res and res["lignes"]:
                res["onglet"] = ws.title
                res.setdefault("titre", _titre(rows, res.pop("_i_entete", 0)))
                candidats.append(res)
    if not candidats:
        detail = f" ({erreurs[0]})" if erreurs else ""
        raise ImportErreur("Proposition : aucun tableau de GRP reconnu. Il faut une colonne ou une ligne de cibles "
                           "et des semaines (numéros, S12, Sem. 12 ou dates)" + detail + ".")
    # Le tableau le plus riche gagne (le plus de valeurs non nulles)
    meilleur = max(candidats, key=lambda r: sum(1 for l in r["lignes"] if l["grp"]))
    _controler(meilleur)
    return meilleur


def _titre(rows, i_entete) -> str:
    return next((str(c).strip() for r in rows[:i_entete] for c in r if isinstance(c, str) and c.strip()), "")


def _ajouter(acc, cible, annee, sem, emission, grp):
    acc[(cible, annee, sem, emission)] += grp


def _resultat(acc, fmt, i_entete, ignorees) -> dict:
    lignes = [{"cible": c, "semaine": s, "emission": e, "grp": g, **({"annee": a} if a else {})}
              for (c, a, s, e), g in sorted(acc.items(), key=lambda k: (k[0][0], k[0][1] or 0, k[0][2], k[0][3]))]
    emissions = list(dict.fromkeys(l["emission"] for l in lignes))
    return {"emissions": emissions, "lignes": lignes, "format": fmt, "_i_entete": i_entete,
            "valeurs_ignorees": ignorees}


def _format_long(rows) -> dict | None:
    """En-tête avec une colonne cible et une colonne semaine ; GRP dans les autres colonnes numériques."""
    for i, r in enumerate(rows[:60]):
        c_cib = next((j for j, v in enumerate(r) if _est(v, MOTS_CIBLE)), None)
        c_sem = next((j for j, v in enumerate(r) if _est(v, MOTS_SEMAINE)), None)
        if c_cib is None or c_sem is None:
            continue
        c_em = next((j for j, v in enumerate(r) if _est(v, MOTS_EMISSION) and j not in (c_cib, c_sem)), None)
        valeurs = {j: str(v).strip() for j, v in enumerate(r)
                   if j not in (c_cib, c_sem, c_em) and str(v or "").strip() and not _ignore(v)}
        if not valeurs:
            raise ImportErreur("colonnes de GRP introuvables à côté de « Cibles » et « Semaines »")
        if c_em is not None and len(valeurs) > 1:  # colonne émission + plusieurs colonnes : on garde la 1re « grp »
            g = [j for j, v in valeurs.items() if "grp" in _simple(v)]
            valeurs = {g[0] if g else min(valeurs): "GRP"}
        acc, ignorees, cible = defaultdict(float), 0, None
        for r2 in rows[i + 1:]:
            if not any(str(v or "").strip() for v in r2) or _ligne_total(r2):
                continue
            if str(r2[c_cib] or "").strip():
                cible = str(r2[c_cib]).strip()
            sem = semaine(r2[c_sem]) if c_sem < len(r2) else None
            if not cible or not sem:
                continue
            for j, nom in valeurs.items():
                em = str(r2[c_em]).strip() if c_em is not None and r2[c_em] else nom
                v = nombre(r2[j]) if j < len(r2) else None
                if v is None:
                    ignorees += 1 if j < len(r2) and str(r2[j] or "").strip() else 0
                    continue
                _ajouter(acc, cible, sem[0], sem[1], em, v)
        if acc:
            return _resultat(acc, "une ligne par semaine", i, ignorees)
    return None


def _format_large(rows) -> dict | None:
    """En-tête avec des semaines en colonnes ; une ligne par cible (et éventuellement par émission)."""
    for i, r in enumerate(rows[:60]):
        cols_sem = {j: semaine(v) for j, v in enumerate(r)}
        cols_sem = {j: s for j, s in cols_sem.items() if s}
        if len(cols_sem) < 3:
            continue
        # Les numéros nus (1, 2, 3…) ne comptent que s'ils se suivent : évite de confondre avec des données
        nus = [s[1] for j, s in sorted(cols_sem.items()) if isinstance(r[j], (int, float)) or str(r[j]).strip().isdigit()]
        if nus and len(nus) == len(cols_sem) and nus != list(range(nus[0], nus[0] + len(nus))):
            continue
        premiere = min(cols_sem)
        c_cib = next((j for j in range(premiere) if _est(r[j], MOTS_CIBLE)), None)
        c_em = next((j for j in range(premiere) if _est(r[j], MOTS_EMISSION)), None)
        if c_cib is None:  # pas d'en-tête : la 1re colonne texte à gauche des semaines
            c_cib = next((j for j in range(premiere)
                          if any(isinstance(x[j], str) and x[j].strip() for x in rows[i + 1:i + 20] if j < len(x))), None)
        if c_cib is None:
            continue
        acc, ignorees, cible, em_courante = defaultdict(float), 0, None, None
        for r2 in rows[i + 1:]:
            if not any(str(v or "").strip() for v in r2) or _ligne_total(r2[:premiere]):
                continue
            if c_cib < len(r2) and str(r2[c_cib] or "").strip():
                cible = str(r2[c_cib]).strip()
            if c_em is not None and c_em < len(r2) and str(r2[c_em] or "").strip():
                em_courante = str(r2[c_em]).strip()
            if not cible or _est(cible, MOTS_CIBLE):
                continue
            for j, (annee, sem) in cols_sem.items():
                v = nombre(r2[j]) if j < len(r2) else None
                if v is None:
                    ignorees += 1 if j < len(r2) and str(r2[j] or "").strip() else 0
                    continue
                _ajouter(acc, cible, annee, sem, em_courante or "Plan", v)
        if acc:
            return _resultat(acc, "une colonne par semaine", i, ignorees)
    return None


def _controler(res: dict) -> None:
    """Avertissements à afficher dans l'aperçu « Proposition comprise »."""
    av = []
    par_cible = defaultdict(lambda: defaultdict(float))
    for l in res["lignes"]:
        par_cible[l["cible"]][(l.get("annee") or 0, l["semaine"])] += l["grp"]
    for c, sems in par_cible.items():
        ks = sorted(k for k, v in sems.items() if v)
        if not ks:
            av.append(f"La cible « {c} » n'a aucun GRP.")
            continue
        nums = [w for _, w in ks]
        if len(set(y for y, _ in ks)) == 1:
            trous = sorted(set(range(nums[0], nums[-1] + 1)) - set(nums))
            if trous:
                av.append(f"« {c} » : semaines sans GRP au milieu du plan ({', '.join(f'S{t}' for t in trous[:8])}"
                          f"{'…' if len(trous) > 8 else ''}).")
        neg = [k for k, v in sems.items() if v < 0]
        if neg:
            av.append(f"« {c} » : valeurs négatives sur {len(neg)} semaine(s).")
    totaux = {c: sum(s.values()) for c, s in par_cible.items()}
    if len(totaux) > 1:
        moy = sum(totaux.values()) / len(totaux)
        for c, t in totaux.items():
            if moy and (t > 5 * moy or t < moy / 5):
                av.append(f"« {c} » : total de {t:.1f} GRP très éloigné des autres cibles (vérifier l'unité ou la ligne).")
    if res.get("valeurs_ignorees"):
        av.append(f"{res['valeurs_ignorees']} cellule(s) non numériques ignorées dans le tableau des GRP.")
    res["avertissements"] = av
    res["resume"] = {c: {"total": round(t, 2), "semaines": sum(1 for v in par_cible[c].values() if v)}
                     for c, t in totaux.items()}
