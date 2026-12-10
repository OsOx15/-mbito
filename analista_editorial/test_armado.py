"""Pruebas rápidas de armado.marcar_palabra_clave y del prefill de General redes.
Correr desde la raíz del proyecto: python -m unittest analista_editorial.test_armado"""
import unittest

from analista_editorial import armado
from analista_editorial.armado import marcar_palabra_clave as m


class MarcarPalabraClave(unittest.TestCase):
    def test_exacta_primera_aparicion(self):
        self.assertEqual(m("Milei apuesta a que LLA gane y LLA crezca", "LLA"),
                         "Milei apuesta a que //LLA// gane y LLA crezca")

    def test_sin_distinguir_mayusculas_respeta_el_texto(self):
        self.assertEqual(m("Milei apuesta a que LLA gane", "lla"), "Milei apuesta a que //LLA// gane")

    def test_exacta_gana_a_la_otra(self):
        self.assertEqual(m("Lla y LLA", "LLA"), "Lla y //LLA//")

    def test_no_aparece(self):
        self.assertEqual(m("Milei apuesta a que gane", "LLA"), "Milei apuesta a que gane")

    def test_ya_marcada(self):
        self.assertEqual(m("Milei apuesta a que //LLA// gane", "Milei"), "Milei apuesta a que //LLA// gane")
        # un paréntesis común no frena la marca: // gana en General redes
        self.assertEqual(m("El BCRA (Banco Central) sube la tasa", "tasa"), "El BCRA (Banco Central) sube la //tasa//")

    def test_vacios(self):
        self.assertEqual(m("Texto", ""), "Texto")
        self.assertEqual(m("", "x"), "")
        self.assertEqual(m(None, None), "")

    def test_varias_palabras_y_tildes(self):
        self.assertEqual(m("Hoy no le alcanzan los votos", "no le alcanzan"), "Hoy //no le alcanzan// los votos")
        self.assertEqual(m("La inflación bajó", "inflacion"), "La inflación bajó")  # sin tilde no es literal


class PrefillRedes(unittest.TestCase):
    D = {"placas": [{"volanta": "Mundo", "frase": "Hoy no le alcanzan los votos", "palabra_clave": "no le alcanzan",
                     "es_cita_textual": False, "atribucion": ""},
                    {"volanta": "Eco", "frase": "Sin clave", "es_cita_textual": False, "atribucion": ""}],
         "carrusel": [{"slide": i, "rol": "x", "titulo": f"Titulo {i}", "texto": "t"} for i in range(1, 6)]}

    def test_placa_con_y_sin_clave(self):
        self.assertEqual(armado.armar_prefill("General redes", "PLACA", "Mundo", self.D, 0)["textos"]["tit"],
                         "Hoy //no le alcanzan// los votos")
        self.assertEqual(armado.armar_prefill("General redes", "PLACA", "Mundo", self.D, 1)["textos"]["tit"],
                         "Sin clave")

    def test_portada_carrusel(self):
        d = {**self.D, "carrusel": [dict(self.D["carrusel"][0], palabra_clave="Titulo")] + self.D["carrusel"][1:]}
        self.assertEqual(armado.armar_prefill("General redes", "CARRUSEL", "Mundo", d)["textos"]["tit"], "//Titulo// 1")

    def test_jueves_no_cambia(self):
        t = armado.armar_prefill("Jueves de CEOs", "PLACA", "Placa con cita", self.D, 0)["textos"]
        self.assertEqual(t["cita"], "Hoy no le alcanzan los votos")


if __name__ == "__main__":
    unittest.main()
