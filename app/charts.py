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


# ---------------------------------------------------------------- style monochrome

TEINTES = ["#4F5BD5", "#F08A24", "#9B8AFB", "#2F6BFF", "#E5484D"]
NOIR, GRIS, GRIS_CLAIR = "#4F5BD5", "#D5D8F8", "#EEF0FE"  # indigo (réalisé), lavande (objectif)


def mini_barres(valeurs: list[float], w: int = 64, h: int = 36) -> str:
    """Petites barres verticales (tendance des dernières semaines) ; la dernière est en noir."""
    v = [x or 0 for x in valeurs][-10:]
    if not v:
        return ""
    m = max(v) or 1
    bw = w / len(v)
    out = [f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg">']
    for i, x in enumerate(v):
        hh = max(2, h * x / m)
        col = NOIR if i == len(v) - 1 else GRIS
        out.append(f'<rect x="{i * bw + bw * .3:.1f}" y="{h - hh:.1f}" width="{bw * .4:.1f}" height="{hh:.1f}" rx="1" fill="{col}"/>')
    out.append("</svg>")
    return "".join(out)


def barres_mono(cible: dict, w: int = 820, h: int = 300) -> str:
    """GRP par semaine : réalisé en noir, objectif en gris clair, fond en grille de cases."""
    L = [l for l in cible["lignes"] if l["passe"] or l["vendu"]]
    if not L:
        return ""
    ml, mr, mt, mb = 40, 8, 10, 26
    pw, ph = w - ml - mr, h - mt - mb
    brut = max(max(l["vendu"] for l in L), max((l["realise"] or 0) for l in L)) * 1.1 or 1
    pas = next(p for p in (0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 10 ** 9) if p * 5 >= brut)
    ymax = pas * 5
    y = lambda v: mt + ph * (1 - v / ymax)
    bw = pw / len(L)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="Inter, Helvetica, Arial, sans-serif" font-size="10">',
           '<defs><pattern id="cases" width="9" height="9" patternUnits="userSpaceOnUse"><rect width="8" height="8" fill="#F7F8FB"/></pattern></defs>',
           f'<rect x="{ml}" y="{mt}" width="{pw}" height="{ph}" fill="url(#cases)"/>']
    for k in range(6):
        v = pas * k
        out.append(f'<text x="{ml - 8}" y="{y(v) + 3:.1f}" text-anchor="end" fill="#9A9A9A">{v:g}</text>')
    for i, l in enumerate(L):
        x0 = ml + i * bw
        out.append(f'<rect x="{x0 + bw * .12:.1f}" y="{y(l["vendu"]):.1f}" width="{bw * .76:.1f}" height="{y(0) - y(l["vendu"]):.1f}" fill="{GRIS}">'
                   f'<title>{escape(l["iso"])} · objectif {l["vendu"]:.2f}</title></rect>')
        if l["passe"]:
            r = l["realise"] or 0
            op = ".45" if l["provisoire"] else "1"
            out.append(f'<rect x="{x0 + bw * .22:.1f}" y="{y(r):.1f}" width="{bw * .56:.1f}" height="{y(0) - y(r):.1f}" fill="{NOIR}" opacity="{op}" rx="1">'
                       f'<title>{escape(l["iso"])} · réalisé {r:.2f} / objectif {l["vendu"]:.2f}{" (provisoire)" if l["provisoire"] else ""}</title></rect>')
        if i % max(1, len(L) // 12) == 0:
            out.append(f'<text x="{x0 + bw / 2:.1f}" y="{h - 8}" text-anchor="middle" fill="#9A9A9A">S{int(l["iso"].split("-S")[1])}</text>')
    out.append("</svg>")
    return "".join(out)


def anneau(parts: list[tuple[str, float]], centre: str, sous: str, d: int = 150) -> str:
    """Graphique en anneau monochrome (du noir au gris clair)."""
    import math
    tot = sum(v for _, v in parts) or 1
    teintes = TEINTES
    r, ep, c = d / 2 - 8, 16, d / 2
    out = [f'<svg viewBox="0 0 {d} {d}" width="{d}" height="{d}" xmlns="http://www.w3.org/2000/svg" font-family="Inter, Helvetica, Arial, sans-serif">']
    a0 = -math.pi / 2
    for i, (_, v) in enumerate(parts):
        a1 = a0 + 2 * math.pi * v / tot - 0.03
        grand = 1 if a1 - a0 > math.pi else 0
        x0, y0, x1, y1 = c + r * math.cos(a0), c + r * math.sin(a0), c + r * math.cos(a1), c + r * math.sin(a1)
        out.append(f'<path d="M{x0:.2f},{y0:.2f} A{r},{r} 0 {grand} 1 {x1:.2f},{y1:.2f}" fill="none" stroke="{teintes[i % 5]}" stroke-width="{ep}"/>')
        a0 = a1 + 0.03
    out.append(f'<text x="{c}" y="{c + 2}" text-anchor="middle" font-size="24" font-weight="700" fill="#1A1A1A">{escape(centre)}</text>'
               f'<text x="{c}" y="{c + 18}" text-anchor="middle" font-size="10" fill="#8A8A8A">{escape(sous)}</text></svg>')
    return "".join(out)
