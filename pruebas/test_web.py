"""Pruebas de la version web: que el sitio se arme bien y que responda lo
mismo que el servidor local. Desde la carpeta del proyecto:

    python -m unittest discover pruebas
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'web'))

import Interfaz  # noqa: E402
import construir  # noqa: E402


class SitioWeb(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.carpeta = tempfile.TemporaryDirectory()
        cls.sitio = construir.construir(Path(cls.carpeta.name) / 'sitio')
        cls.html = (cls.sitio / 'index.html').read_text(encoding='utf-8')

    @classmethod
    def tearDownClass(cls):
        cls.carpeta.cleanup()

    def test_el_puente_carga_antes_que_la_pagina_y_las_fuentes(self):
        puente = self.html.index('<script src="puente.js"></script>')
        self.assertLess(puente, self.html.index('<script>\n'))
        self.assertLess(puente, self.html.index('fonts.googleapis.com/css2'))

    def test_trae_todos_sus_archivos(self):
        for nombre in construir.ARCHIVOS_WEB:
            self.assertTrue((self.sitio / nombre).is_file(), nombre)
        for nombre in construir.ARCHIVOS_PY:
            self.assertEqual((self.sitio / 'py' / nombre).read_bytes(),
                             (RAIZ / nombre).read_bytes(), nombre)

    def test_guarda_con_claves_propias(self):
        self.assertNotIn("Item('programa'", self.html)
        self.assertNotIn("Item('seccion'", self.html)
        self.assertIn("Item('minicompilador.programa'", self.html)

    def test_no_borra_una_carpeta_ajena(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ajeno = Path(carpeta) / 'notas.txt'
            ajeno.write_text('no borrar', encoding='utf-8')
            with self.assertRaises(SystemExit):
                construir.construir(carpeta)
            self.assertTrue(ajeno.exists())


class RespuestasApi(unittest.TestCase):

    def test_compilar_responde_lo_mismo_que_compilar(self):
        fuente = 'INICIO\n    x = 2 + 3;\n    imprimir(x);\nFIN'
        web = json.loads(Interfaz.respuesta_api(
            '/api/compilar', json.dumps({'fuente': fuente})))
        local = json.loads(json.dumps(Interfaz.compilar(fuente), default=str))
        web.pop('ms')
        local.pop('ms')
        self.assertEqual(web, local)
        self.assertEqual(web['salidas'], [['5'], ['5'], ['5']])

    def test_cada_direccion_responde_json(self):
        for ruta in ('/api/casos', '/api/descripciones', '/api/catalogo',
                     '/api/todos'):
            self.assertTrue(json.loads(Interfaz.respuesta_api(ruta)), ruta)

    def test_una_direccion_desconocida_no_responde(self):
        self.assertIsNone(Interfaz.respuesta_api('/api/otra'))


if __name__ == '__main__':
    unittest.main()
