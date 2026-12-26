"""Étape « coffre » du tray : dépôt en plus de Notion, chacun indépendant de l'autre.

Les vraies fonctions du tray tournent dans le banc `banc_tray` : historique, réglage
et coffre dans un dossier temporaire, envoi Notion simulé, aucun appel réseau.
"""
import ast
import datetime
import os
import tempfile
import unittest
from unittest import mock

import banc_tray
import coffre
import history
import import_teams
import source_agenda

FONCTIONS = (
    "_job_pris_en_charge", "_remettre_en_file", "_preparer_transcription",
    "_do_step_notion", "_noter_page_existante", "_envoyer_vers_notion",
    "_process_job", "_participants_job", "_texte_transcript",
    "_do_step_coffre", "_coffre_concerne", "_deposer_dans_coffre",
    "_ecrire_note_coffre", "_noter_echec_coffre", "_historiser_coffre",
    "_requeue_coffre", "_est_termine", "_creer_job_transcript", "_enregistrer_coffre",
    "_sans_erreur_coffre",
)
# Heure locale naïve voulue, comme les `start_time` de l'application.
DEBUT = datetime.datetime(2027, 1, 11, 10, 0)  # noqa: DTZ001
TITRE = "Point budget confidentiel"
NOM_REUNION = f"{TITRE} 2027-01-11 10:00"
TEXTE = "[00:00:01] SPKR_1 : bonjour à tous."


class FauxReglages:
    """`user_config` réduit au réglage du coffre, en mémoire."""

    def __init__(self, coffre_dir):
        self.valeurs = {"coffre_dir": coffre_dir}

    def get(self, cle, defaut=None):
        return self.valeurs.get(cle, defaut)

    def save(self, valeurs):
        self.valeurs.update(valeurs)


def _fil_immediat(target, **_options):
    return mock.MagicMock(start=target)


class BancCoffre(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.racine = tmp.name
        self.coffre = os.path.join(self.racine, "Coffre")
        self.entree = os.path.join(self.coffre, coffre.DOSSIER_ENTREE)
        os.makedirs(self.entree)
        self.regles = os.path.join(self.coffre, coffre.FICHIER_REGLES)
        with open(self.regles, "w", encoding="utf-8") as f:
            f.write("règles")
        self.historique = os.path.join(self.racine, "history.json")
        correctif = mock.patch.object(history, "HISTORY_PATH", self.historique)
        correctif.start()
        self.addCleanup(correctif.stop)
        self.envois = []
        self.reglages = FauxReglages(self.coffre)
        self.espace = banc_tray.charger(FONCTIONS, {
            "coffre": coffre, "hist_mod": history, "import_teams": import_teams,
            "source_agenda": source_agenda, "user_config": self.reglages,
            "push_to_notion": self._push,
            "_save_transcript_local": lambda _job: None,
            "_archive_audio": lambda *_: None,
            "_do_step_transcribe": self._transcrire,
        })

    def _push(self, texte, **_options):
        self.envois.append(texte)
        return {"id": "page-1"}

    def _transcrire(self, job):
        job.transcript = TEXTE
        job.status_transcript = "done"
        return True

    def _job(self, **champs):
        """Job « transcript seul » déjà transcrit."""
        valeurs = {
            "id": "j1", "wav_path": "", "start_time": DEBUT, "duration_min": 30,
            "model_name": "small", "language": "fr", "meeting_type": "A classifier",
            "output_mode": "notion", "meeting_name": NOM_REUNION,
            "status_transcript": "done", "transcript": TEXTE, **champs}
        return self.espace["_Job"](**valeurs)

    def _traiter(self, **champs):
        job = self._job(**champs)
        self.espace["_process_job"](job)
        return job

    def _notes(self):
        return sorted(os.listdir(self.entree))

    def _lire(self, chemin):
        with open(chemin, encoding="utf-8", newline="") as f:
            return f.read()

    def _fichiers(self):
        """Tous les fichiers du dossier temporaire, en chemins relatifs."""
        return {os.path.relpath(os.path.join(dossier, nom), self.racine)
                for dossier, _, noms in os.walk(self.racine) for nom in noms}

    def _attendus(self, *ajouts):
        """Fichiers présents si seuls `ajouts` ont été créés en plus de l'historique."""
        return {os.path.relpath(c, self.racine)
                for c in (self.regles, self.historique, *ajouts)}


class DepotTest(BancCoffre):
    def test_le_corps_de_la_note_est_le_texte_envoye_a_notion(self):
        job = self._traiter(notes="Penser au devis.",
                            participants_invites=["Ana", "Bob"])

        self.assertEqual((job.status_coffre, job.status_notion), ("done", "done"))
        self.assertEqual(self._notes(),
                         ["TR_2027-01-11_1000_point-budget-confidentiel.md"])
        note = self._lire(job.coffre_path)
        self.assertEqual(note.split("## Transcription\n\n")[1], self.envois[0] + "\n")
        self.assertIn("Participants : Ana, Bob", self.envois[0])
        self.assertIn("## Notes manuelles\n\nPenser au devis.\n", note)
        self.assertIn(f'titre: "{TITRE}"\n', note)
        self.assertIn("source: PC\n", note)
        self.assertEqual(history.load()[0]["coffre_path"], job.coffre_path)
        self.assertEqual(history.load()[0]["status_coffre"], "done")

    def test_job_audio(self):
        chemin = os.path.join(self.racine, "reunion.opus")
        with open(chemin, "wb") as f:
            f.write(b"audio")

        job = self._traiter(wav_path=chemin, status_transcript="queued", transcript="")

        self.assertEqual((job.status_coffre, job.status_notion), ("done", "done"))
        self.assertIn(TEXTE, self._lire(job.coffre_path))

    def test_transcription_en_echec_ne_depose_rien(self):
        def _echouer(job):
            job.status_transcript = "error"
            return False

        self.espace["_do_step_transcribe"] = _echouer
        chemin = os.path.join(self.racine, "reunion.opus")

        job = self._traiter(wav_path=chemin, status_transcript="queued", transcript="")

        self.assertEqual(job.status_coffre, "pending")
        self.assertEqual(self._notes(), [])

    def test_transcription_collee(self):
        job = self.espace["_creer_job_transcript"](
            DEBUT, TEXTE, "Atelier", "", "notion")
        self.espace["_process_job"](job)

        self.assertEqual(list(self.espace["_job_queue"]), [job])
        self.assertEqual(job.status_coffre, "done")
        self.assertIn(TEXTE, self._lire(job.coffre_path))

    def test_import_teams_porte_la_source_teams(self):
        job = self._traiter(model_name=import_teams.MODELE_TEAMS)

        self.assertIn("source: Teams\n", self._lire(job.coffre_path))

    def test_sortie_fichier_depose_aussi(self):
        job = self.espace["_creer_job_transcript"](
            DEBUT, TEXTE, "Atelier", "", "fichier")
        self.espace["_process_job"](job)

        self.assertEqual(list(self.espace["_job_queue"]), [job])
        self.assertEqual((job.status_coffre, job.status_notion), ("done", "skipped"))
        self.assertEqual(self.envois, [])
        self.assertEqual(len(self._notes()), 1)

    def test_agenda_et_email_sont_ignores(self):
        for genre in coffre.TYPES_HORS_COFFRE:
            with self.subTest(genre):
                job = self._traiter(meeting_type=genre)

                self.assertEqual(job.status_coffre, "skipped")
                self.assertEqual(self._notes(), [])

    def test_reglage_vide(self):
        self.reglages.valeurs["coffre_dir"] = ""

        job = self._traiter()

        self.assertEqual((job.status_coffre, job.status_notion), ("skipped", "done"))
        self.assertEqual(self._fichiers(), self._attendus())

    def test_un_job_ignore_est_depose_une_fois_le_coffre_active(self):
        job = self._traiter(status_coffre="skipped")

        self.assertEqual(job.status_coffre, "done")
        self.assertEqual(len(self._notes()), 1)


class IndependanceTest(BancCoffre):
    def test_notion_en_echec_la_note_existe(self):
        self.espace["push_to_notion"] = mock.MagicMock(side_effect=OSError("réseau"))

        job = self._traiter()

        self.assertEqual((job.status_coffre, job.status_notion), ("done", "error"))
        self.assertTrue(os.path.isfile(job.coffre_path))

    def _verifier_echec_isole(self, job):
        self.assertEqual((job.status_coffre, job.status_notion), ("error", "done"))
        self.assertEqual(len(self.envois), 1)
        self.assertTrue(job.error_msg.startswith("Coffre : "))
        self.assertEqual(history.load()[0]["status_coffre"], "error")

    def test_coffre_absent(self):
        self.reglages.valeurs["coffre_dir"] = os.path.join(self.racine, "Absent")

        job = self._traiter()

        self._verifier_echec_isole(job)
        self.assertEqual(self._fichiers(), self._attendus())

    def test_exception_inattendue_au_depot(self):
        with mock.patch.object(coffre, "deposer", side_effect=RuntimeError("boum")):
            job = self._traiter()

        self._verifier_echec_isole(job)
        self.assertEqual(self._fichiers(), self._attendus())

    def test_reglage_illisible(self):
        self.reglages.get = mock.MagicMock(side_effect=OSError(13, "Accès refusé"))

        self._verifier_echec_isole(self._traiter())

    def test_le_journal_ne_cite_ni_titre_ni_contenu(self):
        erreur = PermissionError(13, "Accès refusé", f"C:\\x\\TR_{TITRE}.md")
        with mock.patch.object(coffre, "deposer", side_effect=erreur):
            job = self._traiter()

        journal = str(self.espace["_log_error"].call_args_list)
        self.assertIn(job.id, journal)
        self.assertNotIn(TITRE, journal + job.error_msg)
        self.assertNotIn("bonjour", journal)

    def test_un_historique_en_panne_ne_fait_pas_lever(self):
        self.espace["hist_mod"] = mock.MagicMock()
        self.espace["hist_mod"].update.side_effect = OSError("disque")

        self.assertTrue(self.espace["_do_step_coffre"](self._job()))


class RelanceTest(BancCoffre):
    def test_job_traite_deux_fois_un_seul_fichier_inchange(self):
        job = self._traiter()
        avant = self._lire(job.coffre_path)
        self.espace["_preparer_transcription"](job)
        self.assertEqual(job.status_coffre, "done")
        job.transcript, job.status_transcript = "autre texte", "done"

        self.espace["_process_job"](job)

        self.assertEqual(len(self._notes()), 1)
        self.assertEqual(self._lire(job.coffre_path), avant)

    def test_une_note_retiree_ne_revient_pas_seule(self):
        job = self._traiter()
        os.remove(job.coffre_path)

        self.espace["_process_job"](job)

        self.assertEqual(self._notes(), [])

    def test_relance_apres_rangement_par_la_routine(self):
        job = self._traiter()
        rangee = os.path.join(self.coffre, "Transcriptions", "2027-01",
                              os.path.basename(job.coffre_path))
        os.makedirs(os.path.dirname(rangee))
        os.rename(job.coffre_path, rangee)

        self.assertTrue(self.espace["_do_step_coffre"](job, relance=True))

        self.assertEqual(job.status_coffre, "done")
        self.assertEqual(self._notes(), [])

    def test_relance_avec_coffre_inaccessible(self):
        job = self._traiter()
        self.reglages.valeurs["coffre_dir"] = os.path.join(self.racine, "Absent")

        self.assertFalse(self.espace["_do_step_coffre"](job, relance=True))

        self.assertEqual(job.status_coffre, "error")
        self.assertTrue(os.path.isfile(job.coffre_path))

    def test_bouton_apres_erreur_depose_et_efface_le_message(self):
        self.reglages.valeurs["coffre_dir"] = os.path.join(self.racine, "Absent")
        job = self._traiter()
        self.reglages.valeurs["coffre_dir"] = self.coffre
        self.espace["threading"] = mock.MagicMock(Thread=_fil_immediat)

        self.espace["_requeue_coffre"](job)

        self.assertEqual((job.status_coffre, job.error_msg), ("done", ""))
        self.assertEqual(len(self._notes()), 1)
        self.assertEqual(len(self.envois), 1)  # Notion n'est pas renvoyé

    def test_bouton_sans_transcription(self):
        job = self._job(transcript="")

        self.espace["_requeue_coffre"](job)

        self.assertEqual(self._notes(), [])

    def test_preparer_remet_le_depot_a_faire(self):
        for statut in ("error", "skipped", "running", "pending"):
            with self.subTest(statut):
                job = self._job(status_coffre=statut)

                self.espace["_preparer_transcription"](job)

                self.assertEqual(job.status_coffre, "pending")


class ChangementDeCoffreTest(BancCoffre):
    def test_le_bouton_depose_dans_le_nouveau_coffre(self):
        job = self._traiter()
        nouveau = os.path.join(self.racine, "Nouveau")
        entree = os.path.join(nouveau, coffre.DOSSIER_ENTREE)
        os.makedirs(entree)
        with open(os.path.join(nouveau, coffre.FICHIER_REGLES), "w") as f:
            f.write("r")
        self.reglages.valeurs["coffre_dir"] = nouveau

        self.assertTrue(self.espace["_do_step_coffre"](job, relance=True))

        self.assertEqual(os.path.dirname(job.coffre_path), entree)
        self.assertEqual(len(os.listdir(entree)), 1)


class MessagesTest(BancCoffre):
    def test_l_erreur_notion_survit_a_l_echec_puis_au_succes_du_coffre(self):
        job = self._job(status_notion="error", error_msg="401 jeton invalide")
        self.reglages.valeurs["coffre_dir"] = os.path.join(self.racine, "Absent")

        self.espace["_do_step_coffre"](job)
        self.espace["_do_step_coffre"](job)  # deux échecs : pas d'empilement

        self.assertTrue(job.error_msg.startswith("401 jeton invalide | Coffre : "))
        self.assertEqual(job.error_msg.count("Coffre : "), 1)
        self.reglages.valeurs["coffre_dir"] = self.coffre
        self.espace["_do_step_coffre"](job)
        self.assertEqual(job.error_msg, "401 jeton invalide")

    def test_coffre_desactive_efface_son_ancien_message(self):
        job = self._job(status_coffre="pending", error_msg="Coffre : introuvable")
        self.reglages.valeurs["coffre_dir"] = ""

        self.espace["_do_step_coffre"](job)

        self.assertEqual((job.status_coffre, job.error_msg), ("skipped", ""))

    def test_le_bouton_dit_au_journal_s_il_a_cree_une_note(self):
        job = self._job()
        self.espace["threading"] = mock.MagicMock(Thread=_fil_immediat)

        self.espace["_requeue_coffre"](job)
        self.espace["_requeue_coffre"](job)

        messages = [a.args[0] for a in self.espace["_log_error"].call_args_list]
        self.assertEqual(messages, [
            "[j1] Transcription déposée dans le coffre.",
            "[j1] Note déjà dans le coffre : rien de créé."])


class TermineEtReglageTest(BancCoffre):
    def test_termine_exige_le_coffre_fait_ou_sans_objet(self):
        for statut, attendu in (("done", True), ("skipped", True), ("error", False),
                                ("pending", False), ("running", False)):
            with self.subTest(statut):
                job = self._job(status_notion="done", status_coffre=statut)

                self.assertEqual(self.espace["_est_termine"](job, self.coffre), attendu)

    def test_termine_si_le_coffre_est_desactive_ou_le_texte_purge(self):
        job = self._job(status_notion="done", status_coffre="error")

        self.assertTrue(self.espace["_est_termine"](job, ""))
        job.transcript_purge_le = "2027-08-01T10:00:00"
        self.assertTrue(self.espace["_est_termine"](job, self.coffre))

    def test_dossier_valide_enregistre_sans_guillemets(self):
        self.reglages.valeurs["coffre_dir"] = ""

        ok, _ = self.espace["_enregistrer_coffre"](f'  "{self.coffre}{os.sep}"  ')

        self.assertTrue(ok)
        self.assertEqual(self.reglages.valeurs["coffre_dir"], self.coffre)

    def test_dossier_refuse_l_ancienne_valeur_reste(self):
        ok, message = self.espace["_enregistrer_coffre"](self.racine)

        self.assertFalse(ok)
        self.assertIn(coffre.FICHIER_REGLES, message)
        self.assertEqual(self.reglages.valeurs["coffre_dir"], self.coffre)

    def test_vide_desactive(self):
        ok, message = self.espace["_enregistrer_coffre"]("   ")

        self.assertTrue(ok)
        self.assertIn("désactivé", message)
        self.assertEqual(self.reglages.valeurs["coffre_dir"], "")


class CreationsSansDepotTest(unittest.TestCase):
    """Les jobs Agenda et Email naissent « skipped » (fonctions trop liées à Tk)."""

    def test_agenda_et_email(self):
        arbre = ast.parse(banc_tray.CHEMIN_TRAY.read_text(encoding="utf-8"))
        trouves = {}
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Call) and ast.unparse(noeud.func) == "_Job":
                mots = {m.arg: ast.unparse(m.value) for m in noeud.keywords}
                trouves[mots.get("meeting_type")] = mots.get("status_coffre")
        for genre in coffre.TYPES_HORS_COFFRE:
            with self.subTest(genre):
                self.assertEqual(trouves[repr(genre)], "'skipped'")


if __name__ == "__main__":
    unittest.main()
