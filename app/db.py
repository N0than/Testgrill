"""Stockage SQLite : campagnes, propositions, bilans successifs, référentiels."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

# Sur Vercel, seul /tmp est inscriptible (et il n'est pas conservé entre deux exécutions).
_DEFAUT = "/tmp/bilans.db" if os.environ.get("VERCEL") else os.path.join(os.path.dirname(__file__), "..", "data", "bilans.db")
DB_PATH = os.environ.get("BILAN_DB", _DEFAUT)
_pret: set[str] = set()

SCHEMA = """
CREATE TABLE IF NOT EXISTS campagnes (
  id INTEGER PRIMARY KEY, nom TEXT NOT NULL, annonceur TEXT, annee INTEGER NOT NULL,
  seuil REAL NOT NULL DEFAULT 0.05, objectifs TEXT NOT NULL DEFAULT '{}',
  logo_annonceur TEXT, cree_par TEXT, cree_le TEXT
);
CREATE TABLE IF NOT EXISTS propales (
  campagne_id INTEGER PRIMARY KEY REFERENCES campagnes(id) ON DELETE CASCADE,
  fichier TEXT, donnees TEXT NOT NULL, importe_par TEXT, importe_le TEXT
);
CREATE TABLE IF NOT EXISTS bilans (
  id INTEGER PRIMARY KEY, campagne_id INTEGER NOT NULL REFERENCES campagnes(id) ON DELETE CASCADE,
  fichier TEXT, donnees TEXT NOT NULL, date_insertions TEXT, resume TEXT,
  commentaire TEXT NOT NULL DEFAULT '', importe_par TEXT, importe_le TEXT
);
CREATE TABLE IF NOT EXISTS correspondance_cibles (
  cible_propale TEXT PRIMARY KEY, cible_bilan TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS univers (
  cible_bilan TEXT PRIMARY KEY, milliers REAL NOT NULL, annee INTEGER
);
"""


@contextmanager
def connexion():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    if DB_PATH not in _pret:  # création du schéma au premier accès (pas d'événement de démarrage en serverless)
        c.executescript(SCHEMA)
        _pret.add(DB_PATH)
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with connexion() as c:
        c.executescript(SCHEMA)


def maintenant() -> str:
    return datetime.now().isoformat(timespec="seconds")


def correspondance() -> dict:
    with connexion() as c:
        return {r["cible_propale"]: r["cible_bilan"] for r in c.execute("SELECT * FROM correspondance_cibles")}


def univers() -> dict:
    with connexion() as c:
        return {r["cible_bilan"]: r["milliers"] for r in c.execute("SELECT * FROM univers")}


def campagne(cid: int):
    with connexion() as c:
        r = c.execute("SELECT * FROM campagnes WHERE id=?", (cid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["objectifs"] = json.loads(d["objectifs"])
        p = c.execute("SELECT * FROM propales WHERE campagne_id=?", (cid,)).fetchone()
        d["propale"] = {**dict(p), "donnees": json.loads(p["donnees"])} if p else None
        d["bilans"] = [dict(b) for b in c.execute(
            "SELECT id, fichier, date_insertions, resume, commentaire, importe_par, importe_le "
            "FROM bilans WHERE campagne_id=? ORDER BY date_insertions, id", (cid,))]
        for b in d["bilans"]:
            b["resume"] = json.loads(b["resume"] or "{}")
        return d


def bilan(bid: int):
    with connexion() as c:
        r = c.execute("SELECT * FROM bilans WHERE id=?", (bid,)).fetchone()
        return {**dict(r), "donnees": json.loads(r["donnees"])} if r else None
