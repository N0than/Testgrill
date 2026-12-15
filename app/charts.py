"""Graphiques en SVG généré côté serveur : identiques à l'écran et dans le PDF, sans JavaScript."""
from __future__ import annotations

from html import escape

VENDU, REALISE, PROJ, GRILLE, TEXTE = "#9AA5B1", "#1F4E79", "#E07B00", "#E5E8EC", "#4A5560"


def _fmt(v: float) -> str:
    return f"{v:,.0f}".replace(",", " ")


def courbe_cumul(cible: dict, w: int = 720, h: int = 260) -> str:
    """GRP cumulés : vendu (gris), réalisé (bleu), projection (orange pointillé)."""
    L = cible["lignes"]
    if not L:
        return ""
    ml, mr, mt, mb = 48, 16, 16, 28
    pw, ph = w - ml - mr, h - mt - mb
    ymax = max(cible["vendu_total"], cible["projection_haut"], cible["realise"]) * 1.08 or 1
    n = len(L)
    x = lambda i: ml + pw * i / max(1, n - 1)
    y = lambda v: mt + ph * (1 - v / ymax)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" '
           f'font-family="Helvetica, Arial, sans-serif" font-size="10">']
    for k in range(5):
        v = ymax * k / 4
        out.append(f'<line x1="{ml}" x2="{w - mr}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="{GRILLE}"/>'
                   f'<text x="{ml - 6}" y="{y(v) + 3:.1f}" text-anchor="end" fill="{TEXTE}">{_fmt(v)}</text>')
    pas = max(1, n // 10)
    for i in range(0, n, pas):
        out.append(f'<text x="{x(i):.1f}" y="{h - 8}" text-anchor="middle" fill="{TEXTE}">'
                   f'S{L[i]["iso"].split("-S")[1]}</text>')

    def poly(pts, color, extra=""):
        p = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        return f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="2.2" {extra}/>'

    out.append(poly([(x(i), y(l["cum_vendu"])) for i, l in enumerate(L)], VENDU))
    passe = [(i, l) for i, l in enumerate(L) if l["passe"]]
    out.append(poly([(x(i), y(l["cum_realise"])) for i, l in passe], REALISE))
    if passe and passe[-1][0] < n - 1:
        i0, l0 = passe[-1]
        out.append(f'<polygon points="{x(i0):.1f},{y(l0["cum_realise"]):.1f} {x(n - 1):.1f},{y(cible["projection_haut"]):.1f} '
                   f'{x(n - 1):.1f},{y(cible["projection_bas"]):.1f}" fill="{PROJ}" opacity="0.15"/>')
        out.append(poly([(x(i0), y(l0["cum_realise"])), (x(n - 1), y(cible["projection"]))], PROJ,
                        'stroke-dasharray="5 4"'))
    lx = ml + 8
    for lab, col in (("Vendu", VENDU), ("Réalisé", REALISE), ("Projection", PROJ)):
        out.append(f'<rect x="{lx}" y="{mt + 2}" width="10" height="10" fill="{col}"/>'
                   f'<text x="{lx + 14}" y="{mt + 11}" fill="{TEXTE}">{lab}</text>')
        lx += 80
    out.append("</svg>")
    return "".join(out)


def barres_semaine(cible: dict, w: int = 720, h: int = 200) -> str:
    """GRP par semaine : vendu (gris) et réalisé (bleu ; hachuré si provisoire)."""
    L = [l for l in cible["lignes"] if l["passe"] or l["vendu"]]
    if not L:
        return ""
    ml, mr, mt, mb = 40, 10, 10, 26
    pw, ph = w - ml - mr, h - mt - mb
    ymax = max(max(l["vendu"] for l in L), max((l["realise"] or 0) for l in L)) * 1.1 or 1
    bw = pw / len(L)
    y = lambda v: mt + ph * (1 - v / ymax)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" '
           f'font-family="Helvetica, Arial, sans-serif" font-size="9">',
           f'<defs><pattern id="hach" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
           f'<rect width="4" height="4" fill="#fff"/><line x1="0" y1="0" x2="0" y2="4" stroke="{REALISE}" stroke-width="2"/></pattern></defs>']
    for k in range(4):
        v = ymax * k / 3
        out.append(f'<line x1="{ml}" x2="{w - mr}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="{GRILLE}"/>'
                   f'<text x="{ml - 5}" y="{y(v) + 3:.1f}" text-anchor="end" fill="{TEXTE}">{v:.1f}</text>')
    for i, l in enumerate(L):
        x0 = ml + i * bw
        out.append(f'<rect x="{x0 + bw * .1:.1f}" y="{y(l["vendu"]):.1f}" width="{bw * .38:.1f}" '
                   f'height="{ph - (y(l["vendu"]) - mt):.1f}" fill="{VENDU}"><title>{escape(l["iso"])} vendu {l["vendu"]:.1f}</title></rect>')
        if l["passe"]:
            r = l["realise"] or 0
            fill = "url(#hach)" if l["provisoire"] else REALISE
            out.append(f'<rect x="{x0 + bw * .5:.1f}" y="{y(r):.1f}" width="{bw * .38:.1f}" '
                       f'height="{ph - (y(r) - mt):.1f}" fill="{fill}"><title>{escape(l["iso"])} réalisé {r:.1f}</title></rect>')
        if i % max(1, len(L) // 13) == 0:
            out.append(f'<text x="{x0 + bw / 2:.1f}" y="{h - 8}" text-anchor="middle" fill="{TEXTE}">'
                       f'S{l["iso"].split("-S")[1]}</text>')
    out.append("</svg>")
    return "".join(out)


def aire_cumul(cible: dict, w: int = 420, h: int = 230) -> str:
    """Montée en charge : GRP réalisés cumulés (aire colorée) et objectif cumulé (pointillés)."""
    L = cible["lignes"]
    if not L:
        return ""
    col = cible.get("couleur", REALISE)
    uid = "g" + str(abs(hash(cible["cible"])) % 10 ** 6)
    ml, mr, mt, mb = 34, 12, 12, 24
    pw, ph = w - ml - mr, h - mt - mb
    brut = max(cible["vendu_total"], cible["realise"]) * 1.05 or 1
    pas_y = next(p for p in (1, 2, 5, 10, 20, 25, 35, 50, 65, 100, 130, 200, 250, 500, 1000, 10 ** 9) if p * 4 >= brut)
    ymax = pas_y * 4
    n = len(L)
    x = lambda i: ml + pw * i / max(1, n - 1)
    y = lambda v: mt + ph * (1 - v / ymax)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="Inter, Helvetica, Arial, sans-serif" font-size="9">',
           f'<defs><linearGradient id="{uid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{col}" stop-opacity=".28"/>'
           f'<stop offset="1" stop-color="{col}" stop-opacity=".02"/></linearGradient></defs>']
    for k in range(5):
        v = pas_y * k
        out.append(f'<line x1="{ml}" x2="{w - mr}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#EEF1F5"/>'
                   f'<text x="{ml - 6}" y="{y(v) + 3:.1f}" text-anchor="end" fill="#94A3B8">{v:g}</text>')
    for i in range(0, n, max(1, n // 9)):
        out.append(f'<text x="{x(i):.1f}" y="{h - 6}" text-anchor="middle" fill="#94A3B8">S{int(L[i]["iso"].split("-S")[1])}</text>')
    obj = " ".join(f"{x(i):.1f},{y(l['cum_vendu']):.1f}" for i, l in enumerate(L))
    out.append(f'<polyline points="{obj}" fill="none" stroke="#94A3B8" stroke-width="1.4" stroke-dasharray="4 3"/>')
    P = [(i, l) for i, l in enumerate(L) if l["passe"]]
    if P:
        pts = " ".join(f"{x(i):.1f},{y(l['cum_realise']):.1f}" for i, l in P)
        out.append(f'<polygon points="{x(P[0][0]):.1f},{y(0):.1f} {pts} {x(P[-1][0]):.1f},{y(0):.1f}" fill="url(#{uid})"/>')
        out.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round"/>')
        i0, l0 = P[-1]
        out.append(f'<circle cx="{x(i0):.1f}" cy="{y(l0["cum_realise"]):.1f}" r="4" fill="{col}" stroke="#fff" stroke-width="1.5"/>')
    out.append("</svg>")
    return "".join(out)
