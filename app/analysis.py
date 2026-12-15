"""Comparaison vendu / réalisé, projection de fin de campagne et diagnostic des écarts."""
from __future__ import annotations

import math
import re
import statistics
from datetime import date, timedelta

FENETRE_TAUX = 8  # semaines consolidées utilisées pour le taux de livraison


def iso_key(annee: int, semaine: int) -> str:
    return f"{annee}-S{semaine:02d}"


def fin_semaine(key: str) -> date:
    y, w = key.split("-S")
    return date.fromisocalendar(int(y), int(w), 7)


def emission_programme(em: str) -> tuple[str, str]:
    """« TURBO (M6) » -> ("TURBO", "M6")."""
    m = re.match(r"^(.*?)\s*\((.*)\)\s*$", em)
    return (m.group(1).strip(), m.group(2).strip()) if m else (em.strip(), "")


def vendu_par_semaine(propale: dict, cible_propale: str, annee: int, sem_debut: int) -> dict:
    """{iso: {"total": grp, emission: grp}} ; semaines < sem_debut basculent sur l'année suivante."""
    out: dict[str, dict] = {}
    for l in propale["lignes"]:
        if l["cible"] != cible_propale:
            continue
        y = l.get("annee") or (annee + 1 if l["semaine"] < sem_debut else annee)
        k = iso_key(y, l["semaine"])
        d = out.setdefault(k, {"total": 0.0})
        d[l["emission"]] = d.get(l["emission"], 0.0) + l["grp"]
        d["total"] += l["grp"]
    return out


def _fit_couverture(points: list[tuple[float, float]]):
    """Ajuste C = Cmax·(1 − e^(−G/g0)) sur (GRP cumulés, couverture). Retourne f(G) ou None."""
    pts = [(g, c) for g, c in points if g > 0 and c > 0]
    if len(pts) < 3:
        return None
    best = None
    cmin = max(c for _, c in pts)
    for i in range(1, 200):
        cmax = cmin + (100 - cmin) * i / 200
        # g0 par moindres carrés sur la forme linéarisée -ln(1 - C/cmax) = G/g0
        num = den = 0.0
        for g, c in pts:
            y = -math.log(max(1e-9, 1 - c / cmax))
            num += g * y
            den += y * y
        if num <= 0:
            continue
        g0 = num / den
        err = sum((cmax * (1 - math.exp(-g / g0)) - c) ** 2 for g, c in pts)
        if best is None or err < best[0]:
            best = (err, cmax, g0)
    if not best:
        return None
    _, cmax, g0 = best
    return lambda G: cmax * (1 - math.exp(-G / g0))


def analyser(propale: dict, bilan: dict, correspondance: dict, univers: dict,
             annee: int, seuil: float = 0.05, objectifs: dict | None = None) -> dict:
    """correspondance : {cible_propale: cible_bilan}. univers : {cible_bilan: milliers d'individus}."""
    objectifs = objectifs or {}
    semaines_bilan = {w["iso"]: w for w in bilan["semaines"] if w.get("iso")}
    if not semaines_bilan:
        raise ValueError("Bilan sans semaine datée.")
    cles_bilan = sorted(semaines_bilan)
    sem_debut = int(cles_bilan[0].split("-S")[1])
    annee_debut = int(cles_bilan[0].split("-S")[0])
    derniere = cles_bilan[-1]
    conso = date.fromisoformat(bilan["date_consolidation"]) if bilan.get("date_consolidation") else None
    emissions = propale["emissions"]
    progs_plan = {emission_programme(e) for e in emissions}
    # Si aucune émission de la proposition ne correspond à un programme du bilan (proposition sans nom
    # d'émission, ou libellé différent), le plan est déduit des diffusions régulières.
    noms = {p for p, _ in progs_plan}
    semaines_prog: dict = {}
    for i in bilan.get("insertions", []):
        semaines_prog.setdefault((i["programme"], i["chaine"]), set()).add(i["iso"])
    if semaines_prog and not any(p in noms for p, _ in semaines_prog):
        # Programmes diffusés régulièrement = plan ; apparitions ponctuelles = hors plan
        maxi = max(len(v) for v in semaines_prog.values())
        progs_plan = {k for k, v in semaines_prog.items() if len(v) >= 0.25 * maxi}

    resultats = []
    ordre = sorted(correspondance.items(),
                   key=lambda pc: bilan["cibles"].index(pc[1]) if pc[1] in bilan["cibles"] else 99)
    for cp, cb in ordre:
        if cb not in bilan["cibles"]:
            continue
        vendu = vendu_par_semaine(propale, cp, annee_debut if annee is None else annee, sem_debut)
        cles = sorted(set(vendu) | set(semaines_bilan))
        lignes, cum_v, cum_r = [], 0.0, 0.0
        for k in cles:
            v = vendu.get(k, {}).get("total", 0.0)
            w = semaines_bilan.get(k)
            passe = k <= derniere
            r = w["cibles"][cb]["grp"] if w else 0.0
            cum_v += v
            if passe:
                cum_r += r
            lignes.append({
                "iso": k, "vendu": v, "realise": r if passe else None,
                "cum_vendu": cum_v, "cum_realise": cum_r if passe else None,
                "couv": w["cibles"][cb].get("couv") if w else None,
                "nb": w.get("nb", 0) if w else 0,
                "passe": passe,
                "provisoire": passe and conso is not None and fin_semaine(k) > conso,
                "par_emission": {e: vendu.get(k, {}).get(e, 0.0) for e in emissions},
            })

        g = bilan["global"]["cibles"][cb]
        vendu_total = sum(l["vendu"] for l in lignes)
        vendu_a_date = sum(l["vendu"] for l in lignes if l["passe"])
        realise = g["grp"]
        restant = sum(l["vendu"] for l in lignes if not l["passe"])

        diag = diagnostiquer(bilan, cb, lignes, progs_plan)
        # Le taux ne tient compte que des diffusions prévues au plan : le hors-plan est ponctuel.
        plan = {d["iso"]: d["grp_plan"] for d in diag["semaines"]} if bilan.get("insertions") else {}
        for l in lignes:
            l["realise_plan"] = plan.get(l["iso"], l["realise"]) if l["passe"] else None
        fen = [l for l in lignes if l["passe"] and not l["provisoire"] and l["vendu"] > 0][-FENETRE_TAUX:]
        if fen and sum(l["vendu"] for l in fen) > 0:
            taux = sum(l["realise_plan"] for l in fen) / sum(l["vendu"] for l in fen)
            ratios = sorted(l["realise_plan"] / l["vendu"] for l in fen)
            if len(ratios) >= 4:
                q = statistics.quantiles(ratios, n=4)
                bas, haut = min(taux, q[0]), max(taux, q[2])
            else:
                bas, haut = min(ratios + [taux]), max(ratios + [taux])
        else:
            taux = realise / vendu_a_date if vendu_a_date else 1.0
            bas = haut = taux
        projection = realise + restant * taux
        proj_bas, proj_haut = realise + restant * bas, realise + restant * haut

        fit = _fit_couverture([(l["cum_realise"], l["couv"]) for l in lignes
                               if l["passe"] and l["couv"] is not None])
        couv_proj = fit(projection) if fit and restant > 0 else g.get("couv")
        couv_proj = max(couv_proj or 0, g.get("couv") or 0)
        rep_proj = projection / couv_proj if couv_proj else None

        u = univers.get(cb)
        contacts = (lambda grp: grp / 100 * u) if u else (lambda grp: None)
        obj = objectifs.get(cb, {})
        ecart_proj = projection / vendu_total - 1 if vendu_total else 0.0
        ecart_date = realise / vendu_a_date - 1 if vendu_a_date else 0.0

        resultats.append({
            "cible_propale": cp, "cible": cb, "lignes": lignes,
            "vendu_total": vendu_total, "vendu_a_date": vendu_a_date, "realise": realise,
            "ecart_a_date": ecart_date, "restant": restant, "taux": taux,
            "projection": projection, "projection_bas": proj_bas, "projection_haut": proj_haut,
            "ecart_projection": ecart_proj, "alerte": ecart_proj < -seuil,
            "couv": g.get("couv"), "rep": g.get("rep"),
            "couv_projection": couv_proj, "rep_projection": rep_proj,
            "objectif_couv": obj.get("couv"), "objectif_rep": obj.get("rep"),
            "univers": u, "contacts_vendus": contacts(vendu_total),
            "contacts_realises": contacts(realise), "contacts_projection": contacts(projection),
            "diagnostic": diag,
        })

    return {
        "cibles": resultats,
        "derniere_semaine": derniere,
        "date_insertions": bilan.get("date_insertions"),
        "date_consolidation": bilan.get("date_consolidation"),
        "periode": bilan["global"].get("periode"),
        "alerte": any(r["alerte"] for r in resultats),
        "seuil": seuil,
        "cibles_non_rapprochees": [c for c in bilan["cibles"] if c not in correspondance.values()],
    }


def diagnostiquer(bilan: dict, cible: str, lignes: list, progs_plan: set) -> dict:
    """Décompose l'écart de chaque semaine en effet volume, audience et hors plan."""
    noms_plan = {p for p, _ in progs_plan}
    chaines_plan = {(p, c) for p, c in progs_plan}

    def dans_plan(ins):
        return (ins["programme"], ins["chaine"]) in chaines_plan or (
            ins["programme"] in noms_plan and not any(c for p, c in progs_plan if p == ins["programme"]))

    par_sem: dict[str, dict] = {}
    par_type: dict[str, dict] = {}
    par_prog: dict[str, dict] = {}
    for ins in bilan.get("insertions", []):
        grp = ins["grp"].get(cible, 0.0)
        plan = dans_plan(ins)
        s = par_sem.setdefault(ins["iso"], {"n_plan": 0, "grp_plan": 0.0, "n_hors": 0, "grp_hors": 0.0})
        if plan:
            s["n_plan"] += 1
            s["grp_plan"] += grp
        else:
            s["n_hors"] += 1
            s["grp_hors"] += grp
        for dico, cle in ((par_type, ins["type"] or "—"), (par_prog, f"{ins['programme']} ({ins['chaine']})")):
            d = dico.setdefault(cle, {"n": 0, "grp": 0.0, "hors_plan": not plan})
            d["n"] += 1
            d["grp"] += grp
    for d in list(par_type.values()) + list(par_prog.values()):
        d["grp_moyen"] = d["grp"] / d["n"] if d["n"] else 0.0

    passees = [l for l in lignes if l["passe"]]
    ns = [par_sem[l["iso"]]["n_plan"] for l in passees if l["vendu"] > 0 and par_sem.get(l["iso"], {}).get("n_plan")]
    n_ref = statistics.median(ns) if ns else 0
    semaines, tot = [], {"volume": 0.0, "audience": 0.0, "hors_plan": 0.0}
    for l in passees:
        s = par_sem.get(l["iso"], {"n_plan": 0, "grp_plan": 0.0, "n_hors": 0, "grp_hors": 0.0})
        v = l["vendu"]
        vol = (s["n_plan"] - n_ref) / n_ref * v if n_ref else 0.0
        aud = s["grp_plan"] - v - vol
        hors = s["grp_hors"]
        tot["volume"] += vol
        tot["audience"] += aud
        tot["hors_plan"] += hors
        semaines.append({"iso": l["iso"], "vendu": v, "n_plan": s["n_plan"], "n_hors": s["n_hors"],
                         "grp_plan": s["grp_plan"], "grp_hors": hors,
                         "volume": vol, "audience": aud, "ecart": s["grp_plan"] + hors - v,
                         "provisoire": l["provisoire"]})

    constats = []
    sans = [s["iso"] for s in semaines if s["vendu"] > 0 and s["n_plan"] == 0]
    if sans:
        constats.append(f"{len(sans)} semaine(s) vendue(s) sans diffusion dans le plan : {', '.join(sans)}.")
    moins = [s["iso"] for s in semaines if s["vendu"] > 0 and 0 < s["n_plan"] < n_ref]
    if moins:
        constats.append(f"{len(moins)} semaine(s) avec moins de diffusions qu'habituellement ({n_ref:g}) : {', '.join(moins)}.")
    plus = [s["iso"] for s in semaines if s["n_plan"] > n_ref]
    if plus:
        constats.append(f"{len(plus)} semaine(s) avec des diffusions supplémentaires : {', '.join(plus)}.")
    hors = [k for k, d in par_prog.items() if d["hors_plan"]]
    if hors:
        constats.append(f"Diffusions hors plan sur {', '.join(hors)} : {tot['hors_plan']:+.1f} GRP.")
    recent = [s for s in semaines if s["vendu"] > 0 and s["n_plan"] and not s["provisoire"]][-FENETRE_TAUX:]
    if recent:
        perf = sum(s["grp_plan"] for s in recent) / sum(s["vendu"] * s["n_plan"] / n_ref for s in recent) - 1
        sens = "au-dessus" if perf >= 0 else "en dessous"
        constats.append(f"Audience par diffusion sur les {len(recent)} dernières semaines consolidées : "
                        f"{abs(perf):.0%} {sens} de l'audience vendue.")
    principal = max(tot, key=lambda k: abs(tot[k])) if any(tot.values()) else None
    return {"n_ref": n_ref, "semaines": semaines, "totaux": tot, "principal": principal,
            "par_type": par_type, "par_programme": par_prog, "constats": constats}
