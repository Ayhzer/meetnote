"""Libellés de la fenêtre de prise de notes.

La fenêtre se présente comme un bloc-notes portant le titre de la réunion :
elle ne mentionne jamais l'enregistrement en cours.
"""

TITRE_PAR_DEFAUT = "Réunion sans titre"
SUFFIXE_FENETRE = "Notes"


def titre_reunion(nom: str | None) -> str:
    """Titre en tête du bloc-notes : le nom de la réunion, ou un titre neutre."""
    nom = (nom or "").strip()
    return nom or TITRE_PAR_DEFAUT


def titre_fenetre(nom: str | None) -> str:
    """Titre de la barre de fenêtre, façon Bloc-notes : « <réunion> — Notes »."""
    return f"{titre_reunion(nom)} — {SUFFIXE_FENETRE}"
