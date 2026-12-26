"""Banc d'essai de meetnote-tray.py, réservé aux tests.

Le tray n'est pas importable à bas coût (effets de bord, écriture dans le vrai
journal). Le banc en extrait par l'AST la classe `_Job`, l'état de la file et les
seules fonctions demandées, puis les exécute dans un espace de noms où tout le
reste (autres fonctions, modules lourds) est un bouchon.
"""
import ast
import collections
import dataclasses
import datetime
import os
import pathlib
import threading
import types
from unittest import mock

import modeles

CHEMIN_TRAY = pathlib.Path(__file__).parent / "meetnote-tray.py"
ETAT_FILE = ("_job_queue", "_queue_lock", "_work_event", "_worker_busy",
             "_worker_cancel_event", "_current_job", "_jobs_attente_modele",
             "_all_jobs", "_all_jobs_lock", "_envois_notion", "_verrou_coffre",
             "_depots_coffre", "_verrou_icone")


def _cibles(noeud: ast.stmt) -> list[str]:
    """Noms affectés par une affectation de module."""
    if isinstance(noeud, ast.Assign):
        return [c.id for c in noeud.targets if isinstance(c, ast.Name)]
    if isinstance(noeud, ast.AnnAssign) and isinstance(noeud.target, ast.Name):
        return [noeud.target.id]
    return []


def _noms_du_module(noeuds: list) -> list[str]:
    """Tous les noms définis au niveau module, blocs try/if compris."""
    noms = []
    for noeud in noeuds:
        if isinstance(noeud, (ast.Import, ast.ImportFrom)):
            noms += [(a.asname or a.name).split(".")[0] for a in noeud.names]
        elif isinstance(noeud, (ast.FunctionDef, ast.ClassDef)):
            noms.append(noeud.name)
        elif isinstance(noeud, (ast.Try, ast.If)):
            noms += _noms_du_module(noeud.body + noeud.orelse)
        else:
            noms += _cibles(noeud)
    return noms


def _constantes(noeuds: list) -> dict:
    """Affectations de module à valeur littérale (None, False, nombres, textes…)."""
    valeurs = {}
    for noeud in noeuds:
        for nom in _cibles(noeud):
            try:
                valeurs[nom] = ast.literal_eval(noeud.value)
            except ValueError:
                continue  # valeur calculée : reste un bouchon
    return valeurs


def _os_sans_danger() -> types.SimpleNamespace:
    """`os` réduit : `_exit` et `startfile` neutralisés."""
    return types.SimpleNamespace(
        path=os.path, makedirs=os.makedirs, remove=os.remove, listdir=os.listdir,
        _exit=mock.MagicMock(), startfile=mock.MagicMock())


def charger(reelles, remplacements=None, etat=()) -> dict:
    """Espace de noms du tray avec les vraies fonctions `reelles`.

    `etat` : affectations de module à exécuter en plus de `ETAT_FILE`.
    `remplacements` : noms écrasés en dernier (bouchons choisis par le test).
    """
    arbre = ast.parse(CHEMIN_TRAY.read_text(encoding="utf-8"))
    presentes = {n.name for n in arbre.body if isinstance(n, ast.FunctionDef)}
    voulues = set(reelles)
    absentes = voulues - presentes
    if absentes:
        raise KeyError(f"fonctions introuvables dans le tray : {sorted(absentes)}")
    noms_etat = set(ETAT_FILE) | set(etat)

    espace = {nom: mock.MagicMock(name=nom) for nom in _noms_du_module(arbre.body)}
    espace.update(_constantes(arbre.body))
    espace.update(
        __name__="banc_tray_extrait", collections=collections,
        dataclasses=dataclasses, datetime=datetime, os=_os_sans_danger(),
        threading=threading, modeles=modeles)

    retenus = [
        n for n in arbre.body
        if (isinstance(n, ast.ClassDef) and n.name == "_Job")
        or (isinstance(n, ast.FunctionDef) and n.name in voulues)
        or noms_etat.intersection(_cibles(n))
    ]
    module = ast.Module(body=retenus, type_ignores=[])
    exec(compile(module, str(CHEMIN_TRAY), "exec"), espace)  # noqa: S102 — source du dépôt
    espace.update(remplacements or {})
    return espace
