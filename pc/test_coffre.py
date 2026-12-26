"""Tests du dépôt dans le coffre (dossiers temporaires uniquement)."""
import datetime
import os
import tempfile
import threading
import unittest
from unittest import mock

import coffre

try:
    import yaml  # présent via les dépendances de transcription, non déclaré
except ImportError:
    yaml = None

DEBUT = datetime.datetime(2027, 1, 11, 10, 0)  # noqa: DTZ001 — heure locale naïve voulue
PREFIXE = "TR_2027-01-11_1000_"
CLES = ["type", "titre", "date", "duree_min", "participants", "source", "statut",
        "compte_rendu", "notion_id"]
TITRES_PIEGES = (
    'Point "infra" : suite',
    "Chemin C:\\temp\\x",
    "Budget # 2027 - {brouillon} [v2] & *fin*",
    "Réunion 🚀 d'équipe",
    "- tiret | pipe > chevron % @ `",
)


def _rendre(titre="Point infra hebdomadaire", duree=45, texte="Bonjour.", notes="",
            debut=DEBUT, source=coffre.SOURCE_PC):
    return coffre.rendre(titre, debut, duree, source, texte, notes)


def _lignes_entete(contenu):
    return contenu.split("\n")[:11]


def _octets(chemin):
    with open(chemin, "rb") as f:
        return f.read()


def _arborescence(racine):
    """Photo de tous les dossiers et fichiers, contenu compris."""
    photo = {}
    for dossier, sous_dossiers, fichiers in os.walk(racine):
        for nom in sous_dossiers:
            photo[os.path.relpath(os.path.join(dossier, nom), racine)] = None
        for nom in fichiers:
            chemin = os.path.join(dossier, nom)
            photo[os.path.relpath(chemin, racine)] = _octets(chemin)
    return photo


class _AvecCoffre(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.racine = tmp.name
        self.coffre = os.path.join(self.racine, "Coffre")
        self.entree = os.path.join(self.coffre, coffre.DOSSIER_ENTREE)
        os.makedirs(self.entree)
        self._ecrire(os.path.join(self.coffre, coffre.FICHIER_REGLES), "règles")

    def _ecrire(self, chemin, texte):
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "w", encoding="utf-8") as f:
            f.write(texte)

    def _deposer(self, contenu, titre="Point infra"):
        return coffre.deposer(self.coffre, titre, DEBUT, contenu)


class TitreTest(unittest.TestCase):
    def test_accents_et_ligatures(self):
        self.assertEqual(coffre.titre_court("Éléphant à côté, ça gêne", 60),
                         "elephant-a-cote-ca-gene")
        self.assertEqual(coffre.titre_court("Œuvre ŒIL Lætitia Straße", 60),
                         "oeuvre-oeil-laetitia-strasse")

    def test_caracteres_interdits_par_windows(self):
        for interdit in ':/\\*?"<>|':
            with self.subTest(interdit=interdit):
                self.assertEqual(coffre.titre_court(f"a{interdit}b", 60), "a-b")

    def test_emoji_tirets_fusionnes_et_extremites(self):
        self.assertEqual(coffre.titre_court("  🚀 Lancement -- _ projet 🚀 ", 60),
                         "lancement-projet")

    def test_vide(self):
        for titre in ("", "   ", "🚀", ":/?"):
            with self.subTest(titre=titre):
                self.assertEqual(coffre.titre_court(titre, 60), coffre.TITRE_VIDE)

    def test_coupe_sans_tiret_final(self):
        self.assertEqual(coffre.titre_court("abcd efgh", 5), "abcd")
        self.assertEqual(coffre.titre_court("abcdefgh", 5), "abcde")

    def test_suffixe_de_date_du_debut_retire(self):
        self.assertEqual(coffre.titre_sans_date("Point infra 2027-01-11 10:00", DEBUT),
                         "Point infra")
        self.assertEqual(coffre.titre_sans_date("2027-01-11 10:00", DEBUT), "")

    def test_autre_date_conservee(self):
        for nom in ("Bilan 2026-12-01 09:00", "2026-12-01 09:00", "Bilan 2027-01-11",
                    "2027-01-11 10:00 point"):
            with self.subTest(nom=nom):
                self.assertEqual(coffre.titre_sans_date(nom, DEBUT), nom)

    def test_blancs_reduits_et_controles_retires(self):
        nom = " Point\r\n\tinfra \x00 \x7f\x9b\u2028suite "
        self.assertEqual(coffre.titre_sans_date(nom, DEBUT), "Point infra suite")


class NomFichierTest(unittest.TestCase):
    def test_forme_du_nom(self):
        self.assertEqual(coffre.nom_fichier("Point Infra", DEBUT),
                         f"{PREFIXE}point-infra.md")
        self.assertEqual(coffre.nom_fichier("Point Infra", DEBUT, 3),
                         f"{PREFIXE}point-infra_3.md")
        self.assertEqual(coffre.nom_fichier("", DEBUT), f"{PREFIXE}sans-titre.md")

    def test_longueur_suffixe_compris(self):
        for rang in (1, 2, 10):
            with self.subTest(rang=rang):
                nom = coffre.nom_fichier("x" * 200, DEBUT, rang)
                self.assertEqual(len(nom), coffre.LONGUEUR_MAX_NOM)
                self.assertTrue(nom.endswith(".md" if rang == 1 else f"_{rang}.md"))

    def test_debut_avec_fuseau_converti_en_heure_locale(self):
        utc = datetime.datetime(2027, 1, 11, 9, 0, tzinfo=datetime.timezone.utc)
        local = utc.astimezone().replace(tzinfo=None)
        self.assertEqual(coffre.nom_fichier("a", utc), coffre.nom_fichier("a", local))
        self.assertEqual(_rendre(debut=utc), _rendre(debut=local))


class RendreTest(unittest.TestCase):
    def test_contenu_exact(self):
        self.assertEqual(_rendre(), (
            "---\n"
            "type: transcription\n"
            'titre: "Point infra hebdomadaire"\n'
            "date: 2027-01-11T10:00\n"
            "duree_min: 45\n"
            "participants: []\n"
            "source: PC\n"
            "statut: a-traiter\n"
            'compte_rendu: ""\n'
            'notion_id: ""\n'
            "---\n"
            "\n"
            "## Transcription\n"
            "\n"
            "Bonjour.\n"))

    def test_notes_et_fins_de_ligne(self):
        contenu = _rendre(texte="  un\r\ndeux\rtrois  \n",
                          notes="\r\n note A\r\nB \n\n")
        self.assertTrue(contenu.endswith(
            "---\n\n## Notes manuelles\n\nnote A\nB\n\n"
            "## Transcription\n\n  un\ndeux\ntrois  \n"))
        self.assertNotIn("\r", contenu)

    def test_notes_blanches_ignorees(self):
        self.assertNotIn("Notes manuelles", _rendre(notes=" \r\n "))

    def test_duree_arrondie_ou_vide(self):
        for duree, ligne in ((0, "duree_min:"), (0.0, "duree_min:"),
                             (44.4, "duree_min: 44"), (44.5, "duree_min: 45"),
                             (45.5, "duree_min: 46"), (0.2, "duree_min: 0")):
            with self.subTest(duree=duree):
                self.assertEqual(_lignes_entete(_rendre(duree=duree))[4], ligne)

    def test_titre_echappe_sans_yaml(self):
        self.assertEqual(_lignes_entete(_rendre(titre='A "b" \\ c: # 🚀'))[2],
                         'titre: "A \\"b\\" \\\\ c: # 🚀"')
        self.assertEqual(_lignes_entete(_rendre(titre="a\nb\x85c\u2029d\x9f"))[2],
                         'titre: "a b c d"')
        self.assertEqual(_lignes_entete(_rendre(titre=""))[2], 'titre: ""')

    def test_cles_et_ordre_sans_yaml(self):
        lignes = _lignes_entete(_rendre(source=coffre.SOURCE_TEAMS))
        self.assertEqual((lignes[0], lignes[10]), ("---", "---"))
        self.assertEqual([ligne.split(":")[0] for ligne in lignes[1:10]], CLES)
        self.assertEqual(lignes[6], "source: Teams")

    @unittest.skipIf(yaml is None, "PyYAML absent")
    def test_entete_relu_par_yaml(self):
        for titre in TITRES_PIEGES:
            with self.subTest(titre=titre):
                entete = yaml.safe_load(_rendre(titre=titre).split("---\n")[1])
                self.assertEqual(list(entete), CLES)
                self.assertEqual(entete["titre"], titre)
                self.assertEqual(entete["duree_min"], 45)
                self.assertEqual(entete["participants"], [])
                self.assertEqual(entete["compte_rendu"], "")


class NormaliserDossierTest(unittest.TestCase):
    def test_blancs_et_guillemets_englobants(self):
        attendu = os.path.normpath("C:/Notes/Coffre")
        for saisie in (" C:/Notes/Coffre/ ", '"C:/Notes/Coffre"',
                       "'C:/Notes/Coffre'"):
            with self.subTest(saisie):
                self.assertEqual(coffre.normaliser_dossier(saisie), attendu)

    def test_vide_ne_devient_pas_le_dossier_courant(self):
        for saisie in ("", "   ", '""'):
            with self.subTest(saisie):
                self.assertEqual(coffre.normaliser_dossier(saisie), "")


class MotifRefusTest(_AvecCoffre):
    def _verifier_refus(self, dossier):
        avant = _arborescence(self.racine)
        self.assertNotEqual(coffre.motif_refus(dossier), "")
        with self.assertRaises(coffre.CoffreIndisponible):
            coffre.deposer(dossier, "Point", DEBUT, _rendre())
        self.assertEqual(_arborescence(self.racine), avant)

    def test_coffre_valide(self):
        self.assertEqual(coffre.motif_refus(self.coffre), "")

    def test_coffre_non_configure_ou_absent(self):
        self._verifier_refus("")
        self._verifier_refus(os.path.join(self.racine, "Absent"))

    def test_dossier_d_entree_absent(self):
        os.rmdir(self.entree)
        self._verifier_refus(self.coffre)

    def test_fichier_de_regles_absent(self):
        os.remove(os.path.join(self.coffre, coffre.FICHIER_REGLES))
        self._verifier_refus(self.coffre)


class DeposerTest(_AvecCoffre):
    def test_depot_utf8_sans_bom_ni_retour_chariot(self):
        contenu = _rendre(texte="été\r\nfin", notes="à voir\r\nvite")
        chemin = self._deposer(contenu)
        self.assertEqual(chemin, os.path.join(self.entree, f"{PREFIXE}point-infra.md"))
        octets = _octets(chemin)
        self.assertEqual(octets, contenu.encode("utf-8"))
        self.assertFalse(octets.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", octets)
        self.assertEqual(os.listdir(self.entree), [os.path.basename(chemin)])

    def test_collisions_sans_ecrasement(self):
        chemins = [self._deposer(texte) for texte in ("un\n", "deux\n", "trois\n")]
        self.assertEqual([os.path.basename(c) for c in chemins],
                         [f"{PREFIXE}point-infra{s}.md" for s in ("", "_2", "_3")])
        self.assertEqual([_octets(c) for c in chemins],
                         [b"un\n", b"deux\n", b"trois\n"])
        self.assertEqual(len(os.listdir(self.entree)), 3)

    def test_depot_identique_relance_adopte_la_note(self):
        premier = self._deposer("un\n")
        second = self._deposer("deux\n")
        self.assertEqual(self._deposer("un\n"), premier)
        self.assertEqual(self._deposer("deux\n"), second)
        self.assertEqual(len(os.listdir(self.entree)), 2)

    def test_echec_du_renommage_sans_residu(self):
        avant = _arborescence(self.racine)
        refus = PermissionError("verrou")
        bouchon = mock.patch.object(coffre.os, "rename", side_effect=refus)
        with bouchon, self.assertRaises(PermissionError):
            self._deposer("un\n")
        self.assertEqual(_arborescence(self.racine), avant)

    def test_echec_d_ecriture_sans_residu(self):
        avant = _arborescence(self.racine)
        bouchon = mock.patch.object(coffre.os, "fsync", side_effect=OSError("disque"))
        with bouchon, self.assertRaises(OSError):
            self._deposer("un\n")
        self.assertEqual(_arborescence(self.racine), avant)

    def test_depots_concurrents_du_meme_nom(self):
        depart = threading.Barrier(2)
        chemins = {}

        def deposer(contenu):
            depart.wait(timeout=10)
            chemins[contenu] = self._deposer(contenu)

        fils = [threading.Thread(target=deposer, args=(c,)) for c in ("un\n", "deux\n")]
        for fil in fils:
            fil.start()
        for fil in fils:
            fil.join(timeout=30)
        self.assertEqual(len(set(chemins.values())), 2)
        self.assertEqual(len(os.listdir(self.entree)), 2)
        for contenu, chemin in chemins.items():
            self.assertEqual(_octets(chemin), contenu.encode("utf-8"))


class NomPrisAilleursTest(_AvecCoffre):
    ENTETE = "---\nstatut: a-traiter\n---\n\n"

    def _ranger(self, chemin, contenu):
        cible = os.path.join(self.coffre, "Transcriptions", "2027-01",
                             os.path.basename(chemin))
        os.makedirs(os.path.dirname(cible))
        os.remove(chemin)
        self._ecrire(cible, contenu)
        return cible

    def test_autre_texte_apres_rangement_prend_le_rang_suivant(self):
        premier = self._deposer(self.ENTETE + "un\n")
        self._ranger(premier, self.ENTETE + "un\n")

        second = self._deposer(self.ENTETE + "deux\n")

        self.assertEqual(os.path.basename(second), f"{PREFIXE}point-infra_2.md")

    def test_meme_texte_range_et_requalifie_n_est_pas_redepose(self):
        premier = self._deposer(self.ENTETE + "un\n")
        rangee = self._ranger(premier, "---\nstatut: traite\nx: y\n---\n\nun\n")

        self.assertEqual(self._deposer(self.ENTETE + "un\n"), rangee)
        self.assertEqual(os.listdir(self.entree), [])


class DejaDeposeTest(_AvecCoffre):
    def test_chemin_vide_ou_note_disparue(self):
        self.assertFalse(coffre.deja_depose(self.coffre, ""))
        chemin = os.path.join(self.entree, f"{PREFIXE}absente.md")
        self.assertFalse(coffre.deja_depose(self.coffre, chemin))

    def test_note_a_sa_place(self):
        self.assertTrue(coffre.deja_depose(self.coffre, self._deposer("un\n")))

    def test_note_rangee_par_la_routine(self):
        chemin = self._deposer("un\n")
        place = chemin
        for parties in (("Transcriptions", "2027-01"), ("RH", "Transcriptions"),
                        ("RH", "A-arbitrer"), ("_a-supprimer",)):
            with self.subTest(dossier=parties):
                cible = os.path.join(self.coffre, *parties, os.path.basename(chemin))
                os.makedirs(os.path.dirname(cible))
                os.rename(place, cible)
                place = cible
                self.assertTrue(coffre.deja_depose(self.coffre, chemin))

    def test_note_d_un_autre_coffre_ignoree(self):
        chemin = self._deposer("un\n")
        autre = os.path.join(self.racine, "Autre")

        self.assertFalse(coffre.deja_depose(autre, chemin))

    def test_note_retrouvee_dans_le_dossier_d_entree(self):
        chemin = self._deposer("un\n")
        ancien = os.path.join(self.racine, "Ancien", os.path.basename(chemin))
        self.assertTrue(coffre.deja_depose(self.coffre, ancien))


if __name__ == "__main__":
    unittest.main()
