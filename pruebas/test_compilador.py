"""Pruebas del compilador. Desde la carpeta del proyecto:

    python -m unittest discover pruebas
"""
import contextlib
import io
import os
import random
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import Interfaz  # noqa: E402

C = Interfaz.C


def compilar(*lineas):
    return Interfaz.compilar('\n'.join(('INICIO',) + lineas + ('FIN',)))


def codigos(d):
    return re.findall(r'\[([EA]\d+)\]', ' '.join(d['errores'] + d['advertencias']))


class Base(unittest.TestCase):

    def imprime(self, d, *esperado):
        self.assertIsNone(d['fallo'])
        self.assertEqual(d['salidas'], [list(esperado)] * 3)
        self.assertEqual(d['salidas_originales'], list(esperado))


class NombresReservados(Base):
    """Una variable puede llamarse igual que algo interno."""

    def test_no_chocan_con_lo_interno(self):
        for nombre in ('t1', 't2', 'verdadero', 'falso', 'print', '_bloque',
                       'class', 'while', 'True', 'None', '__builtins__',
                       '__debug__', 'L1', 'B0'):
            with self.subTest(nombre=nombre):
                d = compilar(f'{nombre} = 5;', 'x = 2;',
                             'MIENTRAS (x < 20) {', f'x = x + {nombre} * 2;',
                             f'{nombre} = {nombre} + 1;', '}',
                             f'imprimir({nombre});', 'imprimir(x);')
                self.imprime(d, '7', '24')
                self.assertIn([nombre, '7'], d['memoria'])

    def test_el_nombre_nuevo_tampoco_choca(self):
        d = compilar('t1 = 1;', 't1_ = 2;', 'x = 0;',
                     'MIENTRAS (x < 2) {', 'x = x + t1;', '}',
                     'imprimir(t1);', 'imprimir(t1_);')
        self.imprime(d, '1', '2')


class DivisionEntreCero(Base):

    def test_cero_en_una_rama_no_es_error(self):
        self.imprime(compilar('x = 1;', 'd = 5;', 'SI (x > 1) {', 'd = 0;',
                              '}', 'imprimir(10 / d);'), '2')

    def test_cero_en_un_bucle_no_es_error(self):
        self.imprime(compilar('i = 1;', 'd = 5;', 'MIENTRAS (i < 1) {',
                              'd = 0;', 'i = i + 1;', '}',
                              'imprimir(10 / d);'), '2')

    def test_cero_seguro_sigue_siendo_error(self):
        self.assertIn('E12', codigos(compilar('d = 0;', 'imprimir(10 / d);')))
        self.assertIn('E12', codigos(compilar(
            'x = 1;', 'SI (x > 0) {', 'd = 0;', '} SINO {', 'd = 0;', '}',
            'imprimir(1 / d);')))
        self.assertIn('E03', codigos(compilar('imprimir(1 / 0);')))

    def test_al_ejecutar_se_explica(self):
        d = compilar('x = 3;', 'y = x - 3;', 'imprimir(5 / y);')
        self.assertIn('division entre cero', d['fallo'])


class VariableSinValor(Base):

    def test_avisa_si_solo_se_asigna_en_una_rama(self):
        d = compilar('x = 1;', 'SI (x > 5) {', 'y = 3;', '}', 'imprimir(y);')
        self.assertIn('A05', codigos(d))
        self.assertIn("'y'", d['fallo'])

    def test_avisa_en_el_mientras(self):
        self.assertIn('A05', codigos(compilar(
            'i = 0;', 'MIENTRAS (i < 1) {', 'z = 1;', 'i = i + 1;', '}',
            'imprimir(z);')))

    def test_no_avisa_si_las_dos_ramas_asignan(self):
        d = compilar('x = 1;', 'SI (x > 5) {', 'y = 3;', '} SINO {', 'y = 4;',
                     '}', 'imprimir(y);')
        self.assertNotIn('A05', codigos(d))
        self.imprime(d, '4')

    def test_nunca_asignada_sigue_siendo_error(self):
        self.assertIn('E01', codigos(compilar('imprimir(q);')))


class NumerosExtremos(Base):

    def test_decimales_muy_pequenos(self):
        self.imprime(compilar('a = 1.0 / 100000.0;', 'b = a * 2;',
                              'imprimir(b);'), '2e-05')

    def test_decimales_muy_grandes(self):
        self.imprime(compilar('a = 10000000000.5 * 10000000000.0;',
                              'imprimir(a);'), '100000000005000003584')

    def test_un_numero_sin_control_se_detiene(self):
        for inicial in ('2', '2.5', '-3'):
            with self.subTest(inicial=inicial):
                d = compilar(f'x = {inicial};', 'MIENTRAS (x != 0) {',
                             'x = x * x;', '}', 'imprimir(x);')
                self.assertIn('demasiado grande', d['fallo'])

    def test_un_texto_sin_control_se_detiene(self):
        d = compilar('a = "ab";', 'MIENTRAS (a != "") {', 'a = a + a;', '}')
        self.assertIn('demasiado largo', d['fallo'])


class LimiteDeVueltas(Base):

    def test_en_el_limite(self):
        n = C.LIMITE_DE_VUELTAS
        self.imprime(compilar('i = 0;', f'MIENTRAS (i < {n}) {{',
                              'i = i + 1;', '}', 'imprimir(i);'), str(n))

    def test_pasado_el_limite(self):
        d = compilar('MIENTRAS (1 == 1) {', 'x = 1;', '}')
        self.assertIn('no termina', d['fallo'])


class CasosDelInforme(Base):

    def test_programa_del_enunciado(self):
        d = Interfaz.compilar(Interfaz.casos_de_prueba()['Programa del enunciado'])
        self.imprime(d, 'APROBADO')
        self.assertEqual((d['comp']['originales'], d['comp']['optimizadas']),
                         (23, 8))

    def test_todos_los_casos(self):
        filas = Interfaz.resumen_de_casos()
        self.assertEqual(len(filas), 10)
        for fila in filas:
            with self.subTest(caso=fila['nombre']):
                self.assertTrue(fila['errores'] or fila['coinciden'])


class ProgramasAlAzar(unittest.TestCase):
    """El arbol, las cuadruplas originales, las optimizadas y el bytecode
    tienen que dar lo mismo en cualquier programa."""

    # t1 y t2 estan a proposito, son los nombres que usan los temporales
    NOMBRES = ('a', 'b', 't1', 't2')

    def expresion(self, nivel=0):
        k = self.azar.random()
        if nivel > 2 or k < .35:
            return self.azar.choice(('0', '1', '2', '3', '7', '2.5', '0.00001'))
        if k < .65:
            return self.azar.choice(self.NOMBRES)
        if k < .72:
            return '-' + self.expresion(nivel + 1)
        return (f"({self.expresion(nivel + 1)}{self.azar.choice('+-*/')}"
                f"{self.expresion(nivel + 1)})")

    def bloque(self, nivel):
        return '\n'.join(self.instruccion(nivel)
                         for _ in range(self.azar.randint(1, 4)))

    def instruccion(self, nivel):
        k = self.azar.random()
        if k < .5 or nivel > 2:
            return f'{self.azar.choice(self.NOMBRES)} = {self.expresion()};'
        if k < .65:
            return f'imprimir({self.expresion()});'
        if k < .85:
            condicion = (f"{self.expresion(1)}"
                         f"{self.azar.choice(('<', '>', '==', '!=', '<=', '>='))}"
                         f"{self.expresion(1)}")
            sino = f' SINO {{\n{self.bloque(nivel + 1)}\n}}' \
                if self.azar.random() < .5 else ''
            return f'SI ({condicion}) {{\n{self.bloque(nivel + 1)}\n}}{sino}'
        self.contador += 1
        i = f'k{self.contador}'
        return (f'{i} = 0;\nMIENTRAS ({i} < {self.azar.randint(0, 4)}) {{\n'
                f'{self.bloque(nivel + 1)}\n{i} = {i} + 1;\n}}')

    @staticmethod
    def resultado(funcion):
        try:
            return funcion()
        except (ArithmeticError, NameError) as fallo:
            return type(fallo).__name__

    def test_los_cuatro_caminos_coinciden(self):
        self.azar = random.Random(2026)
        comparados = 0
        for _ in range(3000):
            self.contador = 0
            fuente = '\n'.join(
                ['INICIO']
                + [f"{n} = {self.azar.choice(('1', '2', '5', '2.5'))};"
                   for n in self.NOMBRES]
                + [self.bloque(0)]
                + [f'imprimir({n});' for n in self.NOMBRES] + ['FIN'])
            C.hubo_error = False
            C.lexer.lineno = 1
            ast = C.parser.parse(fuente, lexer=C.lexer)
            self.assertFalse(C.hubo_error, fuente)
            if C.analizar_semantica(ast):
                continue
            originales = C.GeneradorTAC().generar_programa(ast)
            with contextlib.redirect_stdout(io.StringIO()):
                optimizadas = C.OptimizadorTAC(originales).optimizar()
            objeto = C.GeneradorPythonBytecode(optimizadas).generar_objeto_codigo()

            esperado = self.resultado(lambda: C.ejecutar_arbol(ast))
            for camino in (
                    lambda: C.ejecutar_cuadruplas(originales)[0],
                    lambda: C.ejecutar_cuadruplas(optimizadas)[0],
                    lambda: C.ejecutar_bytecode(objeto, mostrar=False)[0]):
                self.assertEqual(self.resultado(camino), esperado, fuente)
            comparados += 1
        self.assertGreater(comparados, 2000)


if __name__ == '__main__':
    unittest.main()
