"""Tests des libellés de la fenêtre de prise de notes."""
import unittest

import notes_reunion


class TestTitreReunion(unittest.TestCase):
    def test_nom_de_reunion_repris_tel_quel(self):
        self.assertEqual(notes_reunion.titre_reunion("Comité DSI"), "Comité DSI")

    def test_espaces_retires(self):
        self.assertEqual(notes_reunion.titre_reunion("  Point hebdo \n"), "Point hebdo")

    def test_nom_vide_ou_absent_donne_titre_neutre(self):
        for nom in ("", "   ", None):
            self.assertEqual(notes_reunion.titre_reunion(nom),
                             notes_reunion.TITRE_PAR_DEFAUT)


class TestTitreFenetre(unittest.TestCase):
    def test_titre_fenetre_porte_la_reunion(self):
        self.assertEqual(notes_reunion.titre_fenetre("Comité DSI"),
                         "Comité DSI — Notes")

    def test_titre_fenetre_ne_mentionne_jamais_l_enregistrement(self):
        for nom in ("Comité DSI", "", None):
            titre = notes_reunion.titre_fenetre(nom).lower()
            self.assertNotIn("rec", titre)
            self.assertNotIn("enregistr", titre)


if __name__ == "__main__":
    unittest.main()
