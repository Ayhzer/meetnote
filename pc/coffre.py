"""
Dépôt d'une transcription dans le « coffre » : un dossier de notes Markdown synchronisé.

MeetNote écrit uniquement dans `00_A-traiter/`, sous le nom
`TR_AAAA-MM-JJ_HHMM_titre-court.md`. Les règles du coffre font foi : jamais d'écrasement
(nom pris : `_2`, `_3`…), aucune note supprimée, déplacée ou renommée, et un coffre
inaccessible arrête tout sans rien créer ailleurs.

Module sans tkinter ni état global, bibliothèque standard seule.
"""
import contextlib
import datetime
import json
import logging
import math
import os
import re
import unicodedata
import uuid

_log = logging.getLogger("meetnote")

DOSSIER_ENTREE = "00_A-traiter"
FICHIER_REGLES = "CLAUDE.md"
LONGUEUR_MAX_NOM = 80
TITRE_VIDE = "sans-titre"
TYPES_HORS_COFFRE = ("Agenda", "Email")
SOURCE_PC = "PC"
SOURCE_TEAMS = "Teams"

PREFIXE_NOTE = "TR_"
EXTENSION_NOTE = ".md"
FORMAT_DATE_NOM = "%Y-%m-%d_%H%M"
FORMAT_DATE_ENTETE = "%Y-%m-%dT%H:%M"
FORMAT_DATE_TITRE = "%Y-%m-%d %H:%M"  # suffixe ajouté par MeetNote au nom d'une réunion

# Dossiers où la routine du coffre range les notes traitées (les noms sont stables).
DOSSIER_PAR_MOIS = "Transcriptions"
DOSSIERS_FIXES = (
    (DOSSIER_ENTREE,),
    ("RH", "Transcriptions"),
    ("RH", "A-arbitrer"),
    ("_a-supprimer",),
)

_LIGATURES = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss"})


class CoffreIndisponible(Exception):
    """Le coffre est absent ou incomplet : rien ne doit être écrit."""


def normaliser_dossier(saisie: str) -> str:
    """Chemin saisi débarrassé des blancs et guillemets englobants ; vide si rien."""
    chemin = saisie.strip()
    if len(chemin) >= 2 and chemin[0] == chemin[-1] and chemin[0] in "\"'":
        chemin = chemin[1:-1].strip()
    # normpath("") rendrait « . » : le dossier courant passerait pour configuré.
    return os.path.normpath(chemin) if chemin else ""


def motif_refus(coffre_dir: str) -> str:
    """Chaîne vide si le coffre est utilisable, sinon le motif du refus."""
    if not coffre_dir:
        return "Aucun dossier de coffre n'est configuré."
    if not os.path.isdir(coffre_dir):
        return f"Le dossier du coffre est introuvable : {coffre_dir}"
    # Écarte aussi un dossier homonyme, créé à côté du vrai par un nom mal encodé.
    if not os.path.isfile(os.path.join(coffre_dir, FICHIER_REGLES)):
        return f"Pas un coffre ({FICHIER_REGLES} absent) : {coffre_dir}"
    if not os.path.isdir(os.path.join(coffre_dir, DOSSIER_ENTREE)):
        return f"Le coffre n'a pas de dossier {DOSSIER_ENTREE} : {coffre_dir}"
    return ""


def _heure_locale(debut: datetime.datetime) -> datetime.datetime:
    """Une date avec fuseau est ramenée à l'heure locale, sans fuseau."""
    if debut.utcoffset() is None:
        return debut
    return debut.astimezone().replace(tzinfo=None)


def _sur_une_ligne(texte: str) -> str:
    """Blancs réduits à une espace ; contrôles et non imprimables retirés."""
    garde = "".join(
        c for c in texte
        if c.isspace()
        or (unicodedata.category(c) not in ("Cc", "Cs") and c not in "\ufffe\uffff")
    )
    return " ".join(garde.split())


def titre_sans_date(nom: str, debut: datetime.datetime) -> str:
    """Nom de réunion sans la date de début que MeetNote lui ajoute."""
    propre = _sur_une_ligne(nom)
    date = _heure_locale(debut).strftime(FORMAT_DATE_TITRE)
    if propre == date:
        return ""
    return propre.removesuffix(f" {date}")


def titre_court(titre: str, longueur_max: int) -> str:
    """Titre réduit aux minuscules sans accent, chiffres et tirets."""
    decompose = unicodedata.normalize("NFKD", titre.lower().translate(_LIGATURES))
    sans_accent = "".join(c for c in decompose if not unicodedata.combining(c))
    court = re.sub(r"[^a-z0-9]+", "-", sans_accent).strip("-")
    return court[:longueur_max].rstrip("-") or TITRE_VIDE


def nom_fichier(titre: str, debut: datetime.datetime, rang: int = 1) -> str:
    """Nom complet de la note ; c'est le titre qui raccourcit pour tenir la limite."""
    prefixe = f"{PREFIXE_NOTE}{_heure_locale(debut).strftime(FORMAT_DATE_NOM)}_"
    suffixe = ("" if rang == 1 else f"_{rang}") + EXTENSION_NOTE
    place = LONGUEUR_MAX_NOM - len(prefixe) - len(suffixe)
    return f"{prefixe}{titre_court(titre, place)}{suffixe}"


def _fins_de_ligne_unix(texte: str) -> str:
    return texte.replace("\r\n", "\n").replace("\r", "\n")


def _entete(titre: str, debut: datetime.datetime, duree_min: float,
            source: str) -> str:
    """En-tête YAML attendu par le coffre : une valeur inconnue reste vide."""
    # Une durée nulle n'a jamais été mesurée (import) : champ vide.
    duree = "" if duree_min == 0 else f" {math.floor(duree_min + 0.5)}"
    lignes = (
        "---",
        "type: transcription",
        f"titre: {json.dumps(_sur_une_ligne(titre), ensure_ascii=False)}",
        f"date: {_heure_locale(debut).strftime(FORMAT_DATE_ENTETE)}",
        f"duree_min:{duree}",
        "participants: []",
        f"source: {source}",
        "statut: a-traiter",
        'compte_rendu: ""',
        'notion_id: ""',
        "---",
    )
    return "\n".join(lignes) + "\n"


def rendre(titre: str, debut: datetime.datetime, duree_min: float, source: str,
           texte: str, notes: str) -> str:
    """Contenu complet de la note. `titre` est déjà passé par `titre_sans_date`."""
    parties = [_entete(titre, debut, duree_min, source), "\n"]
    notes_propres = _fins_de_ligne_unix(notes).strip()
    if notes_propres:
        parties.append(f"## Notes manuelles\n\n{notes_propres}\n\n")
    parties.append(f"## Transcription\n\n{_fins_de_ligne_unix(texte)}")
    contenu = "".join(parties)
    return contenu if contenu.endswith("\n") else contenu + "\n"


def _retirer_temporaire(chemin: str) -> None:
    """Retire notre fichier temporaire, sans masquer le résultat du dépôt."""
    try:
        os.remove(chemin)
    except FileNotFoundError:
        pass  # déjà renommé en note
    except OSError as exc:
        _log.warning("Temporaire du coffre non retiré (%s) : %s", exc, chemin)


@contextlib.contextmanager
def _temporaire(dossier: str, contenu: str):
    """Écrit `contenu` dans un temporaire au nom unique, retiré en sortie s'il reste."""
    chemin = os.path.join(dossier, f"meetnote-{uuid.uuid4().hex}.tmp")
    try:
        with open(chemin, "x", encoding="utf-8", newline="\n") as f:
            f.write(contenu)
            f.flush()
            os.fsync(f.fileno())
        yield chemin
    finally:
        _retirer_temporaire(chemin)


def _corps(octets: bytes) -> bytes:
    """Ce qui suit l'en-tête : la routine du coffre ne modifie que lui."""
    texte = octets.replace(b"\r\n", b"\n")
    _, fin_entete, corps = texte.partition(b"\n---\n")
    return (corps if fin_entete else texte).strip()


def _meme_note(chemin: str, octets: bytes) -> bool:
    with open(chemin, "rb") as f:
        return _corps(f.read()) == _corps(octets)


def _homonymes(coffre_dir: str, nom: str) -> list:
    """Notes portant ce nom, dans le dossier d'entrée ou là où la routine les range."""
    chemins = (os.path.join(d, nom) for d in _dossiers_de_notes(coffre_dir))
    return [chemin for chemin in chemins if os.path.isfile(chemin)]


def deposer(coffre_dir: str, titre: str, debut: datetime.datetime,
            contenu: str) -> str:
    """Dépose la note dans le dossier d'entrée et rend son chemin, sans rien écraser.

    Un nom est pris dès qu'il existe quelque part dans le coffre (les liens reposent
    sur lui). Lève `CoffreIndisponible` sans rien créer ; une `OSError` d'écriture est propagée.
    """
    motif = motif_refus(coffre_dir)
    if motif:
        raise CoffreIndisponible(motif)
    dossier = os.path.join(coffre_dir, DOSSIER_ENTREE)
    octets = contenu.encode("utf-8")
    with _temporaire(dossier, contenu) as temporaire:
        rang = 1
        while True:
            nom = nom_fichier(titre, debut, rang)
            pris = _homonymes(coffre_dir, nom)
            if not pris:
                cible = os.path.join(dossier, nom)
                try:
                    # Sous Windows, os.rename refuse une cible existante : c'est la
                    # garantie de non-écrasement (ne pas remplacer par os.replace).
                    os.rename(temporaire, cible)
                    return cible
                except FileExistsError:
                    pris = [cible]  # apparue entre-temps
            # Même corps : notre dépôt, interrompu avant l'historique ou déjà rangé.
            for chemin in pris:
                if os.path.isfile(chemin) and _meme_note(chemin, octets):
                    return chemin
            rang += 1


def _dossiers_de_notes(coffre_dir: str):
    """Dossiers où peut se trouver une note déposée, traitée ou non."""
    for parties in DOSSIERS_FIXES:
        yield os.path.join(coffre_dir, *parties)
    par_mois = os.path.join(coffre_dir, DOSSIER_PAR_MOIS)
    if os.path.isdir(par_mois):
        for mois in os.listdir(par_mois):
            yield os.path.join(par_mois, mois)


def _est_dans(chemin: str, dossier: str) -> bool:
    racine = os.path.normcase(os.path.abspath(dossier))
    try:
        cible = os.path.normcase(os.path.abspath(chemin))
        return os.path.commonpath([cible, racine]) == racine
    except ValueError:  # lecteurs différents
        return False


def deja_depose(coffre_dir: str, chemin: str) -> bool:
    """La note existe-t-elle encore dans ce coffre, à sa place ou rangée ?"""
    if not chemin or not coffre_dir:
        return False
    if _est_dans(chemin, coffre_dir) and os.path.isfile(chemin):
        return True
    return bool(_homonymes(coffre_dir, os.path.basename(chemin)))
