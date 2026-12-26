"""Reprise des jobs au démarrage et garde-fous contre les doublons Notion.

Les vraies fonctions du tray tournent dans le banc `banc_tray` : historique dans un
dossier temporaire, transcription et envoi Notion simulés, aucun appel réseau.
"""
import collections
import dataclasses
import datetime
import os
import tempfile
import threading
import unittest
from unittest import mock

import banc_tray
import history
import modeles

DELAI_S = 10  # plafond d'attente entre fils : jamais atteint si tout va bien
FONCTIONS_FILE = (
    "_job_pris_en_charge", "_remettre_en_file", "_preparer_transcription",
    "_do_step_notion", "_noter_page_existante", "_envoyer_vers_notion",
    "_process_job", "_job_attend_modele", "_worker_loop", "_sans_erreur_coffre",
)
FONCTIONS_REPRISE = (
    "_reprendre_jobs_en_plan", "_envoi_en_plan", "_signaler_envois_interrompus",
)
PAGE = "https://notion.so/page-existante"
TRANSCRIT = {"status_transcript": "done", "transcript": "texte"}


class EvenementArretable(threading.Event):
    """`_work_event` qui signale le repos du worker et sait terminer son fil."""

    def __init__(self):
        super().__init__()
        self.au_repos = threading.Event()
        self.arret = False

    def wait(self, timeout=None):
        if not self.is_set():
            self.au_repos.set()
        super().wait(DELAI_S if timeout is None else timeout)
        if self.arret or not self.is_set():
            raise SystemExit  # termine le fil du worker sans bruit


class FausseRacine:
    """Boucle Tk simulée : les rappels `after` passent dans l'ordre de leurs délais."""

    def __init__(self, apres_rappel_immediat, apres_les_rappels):
        self.rappels = []
        self.rang = 0
        self.apres_rappel_immediat = apres_rappel_immediat
        self.apres_les_rappels = apres_les_rappels

    def after(self, delai_ms, fonction, *args):
        self.rang += 1
        self.rappels.append((delai_ms, self.rang, fonction, args))

    def withdraw(self):
        pass

    def mainloop(self):
        while self.rappels:
            prochain = min(self.rappels, key=lambda r: r[:2])
            self.rappels.remove(prochain)
            delai_ms, _, fonction, args = prochain
            fonction(*args)
            if delai_ms == 0:
                self.apres_rappel_immediat()
        self.apres_les_rappels()


class BancReprise(unittest.TestCase):
    """Base : historique et audio temporaires, compteurs d'appels."""

    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = dossier.name
        chemin = mock.patch.object(history, "HISTORY_PATH",
                                   os.path.join(self.dossier, "history.json"))
        modele = mock.patch.object(modeles, "chemin_modele", return_value="modele")
        for correctif in (chemin, modele):
            correctif.start()
            self.addCleanup(correctif.stop)
        self.transcriptions = collections.Counter()
        self.envois = collections.Counter()

    def _push(self, _texte, **options):
        self.envois[options["title_override"]] += 1
        return {"id": f"page-{options['title_override']}"}

    def _job(self, espace, ident, minute=0, audio=True, **champs):
        """Job dont le nom de réunion est l'identifiant (repère des envois)."""
        chemin = os.path.join(self.dossier, f"{ident}.opus")
        if audio:
            with open(chemin, "wb") as fichier:
                fichier.write(b"audio")
        valeurs = {
            "id": ident, "wav_path": chemin, "duration_min": 1.0, "model_name": "small",
            "start_time": datetime.datetime(2026, 1, 1, 9, minute),  # noqa: DTZ001
            "language": "fr", "meeting_type": "A classifier", "output_mode": "notion",
            "meeting_name": ident, **champs}
        return espace["_Job"](**valeurs)


class DemarrageTest(BancReprise):
    """La vraie `main()` avec deux jobs orphelins et le vrai worker."""

    def _charger_le_demarrage(self):
        self.transcription_commencee = threading.Event()
        self.debloquer = threading.Event()
        self.evenement = EvenementArretable()
        self.addCleanup(self._arreter_worker)
        racine = FausseRacine(
            lambda: self.assertTrue(self.transcription_commencee.wait(DELAI_S)),
            self._vider_la_file)
        return banc_tray.charger(
            [*FONCTIONS_FILE, *FONCTIONS_REPRISE, "main", "_demarrer_worker"],
            remplacements={
                "hist_mod": history, "push_to_notion": self._push,
                "_work_event": self.evenement, "_build_window": lambda: racine,
                "_is_on_battery": lambda: False,
                "_archive_audio": lambda *_: None,
                "_save_transcript_local": lambda _job: None,
                "_do_step_transcribe": self._transcrire,
            })

    def _transcrire(self, job):
        self.transcriptions[job.id] += 1
        job.status_transcript = "running"
        self.transcription_commencee.set()
        self.assertTrue(self.debloquer.wait(DELAI_S))
        job.transcript = f"texte {job.id}"
        job.status_transcript = "done"
        return True

    def _vider_la_file(self):
        """Libère la transcription puis attend que le worker n'ait plus rien à faire."""
        self.evenement.au_repos.clear()
        self.debloquer.set()
        self.assertTrue(self.evenement.au_repos.wait(DELAI_S))

    def _arreter_worker(self):
        self.debloquer.set()
        self.evenement.arret = True
        self.evenement.set()

    def test_une_transcription_et_un_envoi_par_job_repris(self):
        espace = self._charger_le_demarrage()
        history.add(self._job(espace, "ancien", 0, status_transcript="running"))
        history.add(self._job(espace, "recent", 30))

        espace["main"]()

        attendu = {"ancien": 1, "recent": 1}
        self.assertEqual(
            {"transcriptions": dict(self.transcriptions), "envois": dict(self.envois)},
            {"transcriptions": attendu, "envois": attendu})


class FileTest(BancReprise):
    """Fonctions de la file appelées une à une, sans worker."""

    def _charger(self, *fonctions, etat=(), **remplacements):
        self.sur_batterie = False
        bouchons = {
            "hist_mod": history, "push_to_notion": self._push,
            "_is_on_battery": lambda: self.sur_batterie,
            "_warn_if_on_battery": lambda: True,
            "_archive_audio": lambda *_: None,
            "_save_transcript_local": lambda _job: None,
            "_do_step_transcribe": self._transcrire,
        }
        bouchons.update(remplacements)
        return banc_tray.charger([*FONCTIONS_FILE, *fonctions], bouchons, etat=etat)

    def _transcrire(self, job):
        self.transcriptions[job.id] += 1
        job.transcript = f"texte {job.id}"
        job.status_transcript = "done"
        return True

    @staticmethod
    def _en_file(espace):
        return [j.id for j in espace["_job_queue"]]


class RepriseTest(FileTest):
    def _reprendre(self, sur_batterie, *specs):
        """`specs` : (identifiant, champs), du plus ancien au plus récent."""
        espace = self._charger(*FONCTIONS_REPRISE)
        self.sur_batterie = sur_batterie
        jobs = [self._job(espace, ident, rang, **champs)
                for rang, (ident, champs) in enumerate(specs)]
        espace["_all_jobs"].extend(reversed(jobs))  # plus récent en tête, comme l'app
        espace["_reprendre_jobs_en_plan"]()
        return espace

    STATUTS = (("attente", {}), ("coupe", {"status_transcript": "running"}),
               ("echec", {"status_transcript": "error"}),
               ("fini", {"status_transcript": "done"}))

    def test_sur_batterie_les_echecs_ne_sont_pas_retentes(self):
        espace = self._reprendre(True, *self.STATUTS)
        self.assertEqual(self._en_file(espace), ["attente", "coupe"])

    def test_sur_secteur_les_echecs_sont_retentes_du_plus_ancien_au_plus_recent(self):
        espace = self._reprendre(False, *self.STATUTS)
        self.assertEqual(self._en_file(espace), ["attente", "coupe", "echec"])
        self.assertTrue(espace["_work_event"].is_set())
        self.assertEqual({e["status_transcript"] for e in history.load()}, {"queued"})
        espace["_refresh_ui"].assert_not_called()  # la boucle Tk n'est pas lancée

    def test_agenda_et_audio_absent_sont_exclus(self):
        espace = self._reprendre(
            False, ("agenda", {"meeting_type": "Agenda"}),
            ("sans_fichier", {"audio": False}), ("sans_chemin", {"wav_path": ""}))
        self.assertEqual(self._en_file(espace), [])
        self.assertFalse(espace["_work_event"].is_set())

    def test_un_job_transcrit_non_parti_est_repris_sans_retranscription(self):
        espace = self._reprendre(
            False,
            ("importe", {**TRANSCRIT, "wav_path": "", "audio": False}),
            ("pendant_coffre", {**TRANSCRIT, "status_coffre": "running"}),
            ("coffre_reste", {**TRANSCRIT, "status_notion": "skipped"}))
        self.assertEqual(self._en_file(espace),
                         ["importe", "pendant_coffre", "coffre_reste"])
        self.assertEqual({j.transcript for j in espace["_job_queue"]}, {"texte"})

    def test_rien_ne_repart_seul_une_seconde_fois(self):
        espace = self._reprendre(
            False,
            ("fait", {**TRANSCRIT, "status_notion": "done",
                      "status_coffre": "done"}),
            ("ancien", {**TRANSCRIT, "status_coffre": "skipped"}),
            ("erreur", {**TRANSCRIT, "status_notion": "error"}),
            ("page", {**TRANSCRIT, "status_coffre": "done", "notion_url": PAGE}))
        self.assertEqual(self._en_file(espace), [])

    def test_un_envoi_coupe_est_signale_sans_etre_repris(self):
        espace = self._reprendre(
            False, ("coupe", {**TRANSCRIT, "status_notion": "running",
                              "status_coffre": "done"}))
        job = espace["_all_jobs"][0]
        self.assertEqual(self._en_file(espace), [])
        self.assertEqual(job.status_notion, "error")
        self.assertIn("interrompu", job.error_msg)
        self.assertEqual(history.load()[0]["status_notion"], "error")

    def test_job_audio_transcrit_part_sans_modele_ni_whisper(self):
        espace = self._reprendre(False, ("audio", TRANSCRIT))
        espace["_do_step_coffre"] = mock.MagicMock()
        job = espace["_job_queue"].popleft()

        with mock.patch.object(modeles, "chemin_modele", return_value=None):
            self.assertFalse(espace["_job_attend_modele"](job))
        espace["_process_job"](job)

        self.assertEqual(self.transcriptions["audio"], 0)
        self.assertEqual(self.envois["audio"], 1)


class RefusDeDoublonTest(FileTest):
    def _prendre_en_charge(self, espace, job, ou):
        if ou == "en cours":
            espace["_current_job"] = job
        elif ou == "en file":
            espace["_job_queue"].append(job)
        else:
            espace["_jobs_attente_modele"].append(job)

    def test_refus_sans_aucune_modification(self):
        for ou in ("en cours", "en file", "en attente"):
            with self.subTest(ou):
                espace = self._charger()
                job = self._job(espace, "a", status_transcript="running",
                                transcript="déjà là")
                self._prendre_en_charge(espace, job, ou)
                avant = dataclasses.asdict(job)
                taille = len(espace["_job_queue"])

                accepte = espace["_remettre_en_file"](
                    job, preparer=espace["_preparer_transcription"])

                self.assertFalse(accepte)
                self.assertEqual(dataclasses.asdict(job), avant)
                self.assertEqual(len(espace["_job_queue"]), taille)

    def test_relancer_le_job_en_cours_ne_change_rien(self):
        espace = self._charger("_requeue_transcribe", "_changer_modele_en_attente")
        job = self._job(espace, "a", status_transcript="running", transcript="déjà là")
        espace["_current_job"] = job

        espace["_requeue_transcribe"](job, "medium")

        self.assertEqual((job.transcript, job.model_name), ("déjà là", "small"))
        self.assertEqual(self._en_file(espace), [])
        espace["_set_status"].assert_called_once()

    def test_relance_acceptee_applique_le_modele_choisi(self):
        espace = self._charger("_requeue_transcribe", "_changer_modele_en_attente")
        job = self._job(espace, "a", status_transcript="error", transcript="ancien")

        espace["_requeue_transcribe"](job, "medium")

        self.assertEqual((job.transcript, job.model_name), ("", "medium"))
        self.assertEqual(self._en_file(espace), ["a"])

    def test_tout_transcrire_ignore_le_job_en_cours_d_archivage(self):
        espace = self._charger("_bulk_transcribe_all")
        courant = self._job(espace, "courant", transcript="intact")
        libre = self._job(espace, "libre", 30, status_transcript="error")
        espace["_all_jobs"].extend([libre, courant])
        espace["_current_job"] = courant

        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            espace["_bulk_transcribe_all"]()

        self.assertEqual(self._en_file(espace), ["libre"])
        self.assertEqual(courant.transcript, "intact")

    def _relancer_en_attente(self):
        espace = self._charger(
            "_requeue_transcribe", "_changer_modele_en_attente", "_demander_modele",
            "_liberer_jobs_attente", etat=("_dl_annuler",))
        job = self._job(espace, "a", model_name="large-v3")
        espace["_jobs_attente_modele"].append(job)
        espace["_requeue_transcribe"](job, "small")
        return espace, job

    def test_job_en_attente_relance_avec_un_modele_present(self):
        espace, job = self._relancer_en_attente()

        self.assertEqual(job.model_name, "small")
        self.assertEqual(self._en_file(espace), ["a"])
        self.assertEqual(espace["_jobs_attente_modele"], [])

    def test_job_en_attente_relance_avec_un_modele_absent(self):
        with mock.patch.object(modeles, "chemin_modele", return_value=None):
            espace = self._charger(
                "_requeue_transcribe", "_changer_modele_en_attente",
                _demander_modele=mock.MagicMock())
            job = self._job(espace, "a", model_name="large-v3")
            espace["_jobs_attente_modele"].append(job)
            espace["_requeue_transcribe"](job, "medium")

        self.assertEqual(job.model_name, "medium")
        self.assertEqual(self._en_file(espace), [])
        self.assertEqual(espace["_jobs_attente_modele"], [job])
        espace["_demander_modele"].assert_called_once_with("medium")


class WorkerTest(FileTest):
    def _derouler(self, attend_modele):
        """Passe un job dans le vrai worker ; retourne les `_current_job` observés."""
        evenement = EvenementArretable()
        vus = []
        espace = self._charger(_work_event=evenement)

        def _attend(_job):
            vus.append(espace["_current_job"])
            return attend_modele

        espace["_job_attend_modele"] = _attend
        espace["_process_job"] = lambda _job: None
        job = self._job(espace, "a")
        espace["_job_queue"].append(job)
        evenement.set()
        fil = threading.Thread(target=espace["_worker_loop"], daemon=True)
        fil.start()
        self.assertTrue(evenement.au_repos.wait(DELAI_S))
        vus.append(espace["_current_job"])
        evenement.arret = True
        evenement.set()
        fil.join(DELAI_S)
        return job, vus

    def test_le_job_sorti_de_la_file_est_aussitot_le_job_courant(self):
        for attend_modele in (False, True):
            with self.subTest(attend_modele=attend_modele):
                job, vus = self._derouler(attend_modele)
                self.assertEqual(vus, [job, None])


class PendantUnBoutonTest(FileTest):
    """Un envoi ou un dépôt lancé par bouton interdit la retranscription."""

    def _differer(self, espace):
        cibles = []

        def _fil(target, **_options):
            cibles.append(target)
            return mock.MagicMock()

        espace["threading"] = mock.MagicMock(Thread=_fil)
        return cibles

    def test_depot_en_attente(self):
        espace = self._charger("_requeue_coffre")
        espace["_do_step_coffre"] = mock.MagicMock(return_value=False)
        cibles = self._differer(espace)
        job = self._job(espace, "a", status_transcript="done", transcript="texte")
        espace["_requeue_coffre"](job)
        espace["_requeue_coffre"](job)  # double clic

        accepte = espace["_remettre_en_file"](
            job, preparer=espace["_preparer_transcription"])

        self.assertFalse(accepte)
        self.assertEqual((len(cibles), job.transcript), (1, "texte"))
        cibles[0]()
        self.assertTrue(espace["_remettre_en_file"](job))

    def test_envoi_en_cours_ni_retranscription_ni_statut_modifie(self):
        vus = []

        def _push(texte, **options):
            vus.append((espace["_remettre_en_file"](
                job, preparer=espace["_preparer_transcription"]), job.transcript))
            espace["_requeue_notion"](job)
            cibles[-1]()  # second clic pendant l'envoi
            vus.append((job.status_notion, history.load()[0]["status_notion"]))
            return self._push(texte, **options)

        espace = self._charger("_requeue_notion", push_to_notion=_push)
        cibles = self._differer(espace)
        job = self._job(espace, "a", status_transcript="done", transcript="texte")

        espace["_requeue_notion"](job)
        cibles[0]()

        self.assertEqual(vus, [(False, "texte"), ("running", "running")])
        self.assertEqual((self.envois["a"], job.status_notion), (1, "done"))


class SelecteurDeModeleTest(FileTest):
    def _relancer_en_file(self, **champs):
        espace = self._charger("_requeue_transcribe", "_changer_modele_en_attente")
        job = self._job(espace, "a", model_name="large-v3", **champs)
        autre = self._job(espace, "b")
        espace["_job_queue"].extend([autre, job])
        espace["_requeue_transcribe"](job, "small")
        return espace, job

    def test_job_en_file_change_de_modele_sans_changer_de_place(self):
        espace, job = self._relancer_en_file()

        self.assertEqual(job.model_name, "small")
        self.assertEqual(self._en_file(espace), ["b", "a"])

    def test_job_en_file_pour_le_seul_envoi_refuse(self):
        espace, job = self._relancer_en_file(
            status_transcript="done", transcript="texte")

        self.assertEqual((job.model_name, job.transcript), ("large-v3", "texte"))
        espace["_set_status"].assert_called_once()

    def test_tout_transcrire_relance_le_telechargement_attendu(self):
        espace = self._charger(
            "_bulk_transcribe_all", "_noms_attendus_par_les_jobs",
            _demander_modele=mock.MagicMock())
        job = self._job(espace, "a", model_name="large-v3")
        espace["_all_jobs"].append(job)
        espace["_jobs_attente_modele"].append(job)

        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            espace["_bulk_transcribe_all"]()

        espace["_demander_modele"].assert_called_once_with("large-v3")


class SurvieDuWorkerTest(FileTest):
    def test_une_exception_hors_du_job_ne_tue_pas_le_worker(self):
        evenement = EvenementArretable()
        espace = self._charger(
            _work_event=evenement,
            _refresh_ui=mock.MagicMock(side_effect=OSError("icône")))
        espace["_job_attend_modele"] = mock.MagicMock(side_effect=OSError("modèle"))
        jobs = [self._job(espace, "a"), self._job(espace, "b", 1)]
        espace["_job_queue"].extend(jobs)
        evenement.set()
        fil = threading.Thread(target=espace["_worker_loop"], daemon=True)
        fil.start()

        self.assertTrue(evenement.au_repos.wait(DELAI_S))

        self.assertTrue(fil.is_alive())
        self.assertEqual(espace["_job_attend_modele"].call_count, 2)
        self.assertIsNone(espace["_current_job"])
        evenement.arret = True
        evenement.set()
        fil.join(DELAI_S)

    def test_l_icone_n_est_jamais_mise_a_jour_par_deux_fils(self):
        dedans, chevauchements = [], []

        class Icone:
            def __setattr__(self, _nom, _valeur):
                if dedans:
                    chevauchements.append(1)
                dedans.append(1)
                threading.Event().wait(0.001)
                dedans.pop()

        espace = banc_tray.charger(["_refresh_ui"], {"_icon": Icone(), "_root": None})
        fils = [threading.Thread(
            target=lambda: [espace["_refresh_ui"]() for _ in range(5)], daemon=True)
            for _ in range(3)]
        for fil in fils:
            fil.start()
        for fil in fils:
            fil.join(DELAI_S)

        self.assertEqual(chevauchements, [])


class EnvoiNotionTest(FileTest):
    def _retranscrire_une_page(self, status_notion):
        espace = self._charger("_requeue_transcribe", "_changer_modele_en_attente")
        job = self._job(espace, "a", status_transcript="done", transcript="ancien",
                        notion_url=PAGE, status_notion=status_notion)
        espace["_requeue_transcribe"](job)
        espace["_process_job"](job)
        self.espace = espace
        return job

    def test_retranscrire_un_job_deja_envoye_n_envoie_rien(self):
        job = self._retranscrire_une_page("done")

        self.assertEqual(self.transcriptions["a"], 1)
        self.assertEqual(sum(self.envois.values()), 0)
        # Ni renvoyé, ni annoncé comme transmis : la purge ne doit pas l'emporter.
        self.assertEqual((job.status_notion, job.notion_url), ("pending", PAGE))
        self.assertEqual(history.load()[0]["status_notion"], "pending")
        journal = str(self.espace["_log_error"].call_args_list)
        self.assertIn("Re-push Notion", journal)

    def test_une_erreur_notion_passee_reste_affichee(self):
        job = self._retranscrire_une_page("error")

        self.assertEqual(sum(self.envois.values()), 0)
        self.assertEqual(job.status_notion, "error")

    def test_le_bouton_renvoie_une_page(self):
        def _fil(target, **_options):
            return mock.MagicMock(start=target)  # exécution immédiate

        espace = self._charger("_requeue_notion")
        espace["threading"] = mock.MagicMock(Thread=_fil)
        job = self._job(espace, "a", transcript="texte", notion_url=PAGE)

        espace["_requeue_notion"](job)

        self.assertEqual(self.envois["a"], 1)
        self.assertEqual(job.status_notion, "done")

    def test_premier_envoi_depuis_une_carte_perimee_ne_cree_pas_de_doublon(self):
        """Carte affichée avant la fin de l'envoi du worker : bouton « → Notion »."""
        espace = self._charger("_requeue_notion")
        espace["threading"] = mock.MagicMock(
            Thread=lambda target, **_options: mock.MagicMock(start=target))
        job = self._job(espace, "a", transcript="texte", output_mode="fichier")

        espace["_requeue_notion"](job, renvoi=False)
        espace["_requeue_notion"](job, renvoi=False)

        self.assertEqual(self.envois["a"], 1)
        self.assertEqual((job.status_notion, job.output_mode), ("done", "notion"))

    def test_deux_envois_simultanes_creent_une_seule_page(self):
        commence, debloquer = threading.Event(), threading.Event()

        def _push_lent(texte, **options):
            if not commence.is_set():  # seul le premier envoi reste en suspens
                commence.set()
                self.assertTrue(debloquer.wait(DELAI_S))
            return self._push(texte, **options)

        espace = self._charger(push_to_notion=_push_lent)
        job = self._job(espace, "a", transcript="texte")
        premier = threading.Thread(
            target=espace["_do_step_notion"], args=(job, True), daemon=True)
        premier.start()
        self.assertTrue(commence.wait(DELAI_S))

        second = espace["_do_step_notion"](job, renvoi=True)
        debloquer.set()
        premier.join(DELAI_S)

        self.assertFalse(second)
        self.assertEqual(self.envois["a"], 1)
        self.assertEqual(espace["_envois_notion"], set())

    def test_un_envoi_en_echec_libere_le_garde(self):
        espace = self._charger(
            push_to_notion=mock.MagicMock(side_effect=OSError("réseau")))
        job = self._job(espace, "a", transcript="texte")

        self.assertFalse(espace["_do_step_notion"](job))

        self.assertEqual(job.status_notion, "error")
        self.assertEqual(espace["_envois_notion"], set())


if __name__ == "__main__":
    unittest.main()
