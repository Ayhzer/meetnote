"""Un fichier audio importé appartient à l'utilisateur : MeetNote ne l'efface jamais.

Vraies fonctions du tray dans le banc `banc_tray` ; archives, tmp et originaux dans
un dossier temporaire, transcription simulée, archivage par simple copie (sans ffmpeg).
"""
import datetime
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

import banc_tray
import notion_push
import retention

FONCTIONS = ("_process_job", "_archive_audio", "_import_audio_file",
             "_est_wav_temporaire")
# Heure locale naïve voulue, comme les `start_time` de l'application.
DEBUT = datetime.datetime(2027, 1, 11, 10, 0)  # noqa: DTZ001
HORODATAGE = "20270111_100000"
AUDIO = b"RIFF audio de la reunion"


class BancAudio(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archives = os.path.join(tmp.name, "MeetNote", "audio")
        self.tmp = os.path.join(tmp.name, "MeetNote", "tmp")
        self.ailleurs = os.path.join(tmp.name, "Dictaphone")
        for dossier in (self.archives, self.tmp, self.ailleurs):
            os.makedirs(dossier)
        correctif = mock.patch.object(notion_push, "_find_ffmpeg", return_value=None)
        correctif.start()
        self.addCleanup(correctif.stop)
        self.transcription_ok = True
        self.espace = banc_tray.charger(FONCTIONS, {
            "config": types.SimpleNamespace(
                AUDIO_ARCHIVE_DIR=self.archives, TEMP_DIR=self.tmp,
                WHISPER_MODEL="small", WHISPER_LANGUAGE="fr"),
            "retention": retention, "shutil": shutil,
            "_model_var": None, "_lang_var": None, "_type_var": None,
            "_output_var": None, "_root": None, "_history_win": None,
            "_save_transcript_local": lambda _job: None,
            "_do_step_transcribe": self._transcrire,
        })

    def _transcrire(self, job):
        job.status_transcript = "done" if self.transcription_ok else "error"
        return self.transcription_ok

    def _fichier(self, dossier, nom):
        chemin = os.path.join(dossier, nom)
        with open(chemin, "wb") as f:
            f.write(AUDIO)
        return chemin

    def _importer(self, chemin):
        """Import par la vraie fonction de l'application, puis traitement du job."""
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=chemin):
            self.espace["_import_audio_file"]()
        job = self.espace["_job_queue"].popleft()
        self.espace["_process_job"](job)
        return job

    def _enregistrement(self, chemin, nom="Point budget"):
        job = self.espace["_Job"](
            id="20270111_103000", wav_path=chemin, start_time=DEBUT, duration_min=30,
            model_name="small", language="fr", meeting_type="A classifier",
            output_mode="notion", meeting_name=nom)
        self.espace["_process_job"](job)
        return job

    def _verifier_intact(self, chemin):
        with open(chemin, "rb") as f:
            self.assertEqual(f.read(), AUDIO)


class ImportAudioTest(BancAudio):
    def test_l_original_est_conserve_ou_qu_il_soit(self):
        cas = {
            "ailleurs": (self.ailleurs, "dictee.wav"),
            "archive d'un autre enregistrement":
                (self.archives, "meetnote_20261209_155510_Gouvernance.opus"),
            "dossier tmp de MeetNote": (self.tmp, "rec_20261209_155510.wav"),
        }
        for libelle, (dossier, nom) in cas.items():
            with self.subTest(libelle):
                original = self._fichier(dossier, nom)

                job = self._importer(original)

                self._verifier_intact(original)
                self.assertNotEqual(job.wav_path, original)
                self.assertTrue(retention.est_sous_dossier(job.wav_path, self.archives))
                self._verifier_intact(job.wav_path)

    def test_l_original_est_conserve_si_la_transcription_echoue(self):
        self.transcription_ok = False
        original = self._fichier(self.ailleurs, "dictee.wav")

        self._importer(original)

        self._verifier_intact(original)

    def test_l_original_est_conserve_si_l_archivage_echoue(self):
        original = self._fichier(self.ailleurs, "dictee.wav")
        self.espace["shutil"] = mock.MagicMock(copy2=mock.Mock(side_effect=OSError))

        job = self._importer(original)

        self._verifier_intact(original)
        self.assertEqual(job.wav_path, original)


class EnregistrementTest(BancAudio):
    def test_le_wav_temporaire_est_toujours_retire_une_fois_archive(self):
        temporaire = self._fichier(self.tmp, f"rec_{HORODATAGE}.wav")

        job = self._enregistrement(temporaire)

        self.assertFalse(os.path.exists(temporaire))
        self._verifier_intact(job.wav_path)

    def test_le_wav_temporaire_est_garde_si_l_archivage_echoue(self):
        temporaire = self._fichier(self.tmp, f"rec_{HORODATAGE}.wav")
        self.espace["shutil"] = mock.MagicMock(copy2=mock.Mock(side_effect=OSError))

        self._enregistrement(temporaire)

        self._verifier_intact(temporaire)

    def test_retranscrire_apres_renommage_ne_double_pas_l_archive(self):
        """Une seconde copie porterait l'horodatage du job : jamais purgée."""
        archive = self._fichier(self.archives, f"meetnote_{HORODATAGE}_Ancien.opus")

        job = self._enregistrement(archive, nom="Nouveau nom")

        self.assertEqual(os.listdir(self.archives), [os.path.basename(archive)])
        self.assertEqual(job.wav_path, archive)
        self._verifier_intact(archive)


if __name__ == "__main__":
    unittest.main()
