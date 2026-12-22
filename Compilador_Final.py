import keyword
import math
import re

import ply.lex as lex
import ply.yacc as yacc

# ---------------------------------------------------------------------------
# PROYECTO INTEGRADOR - 2do PARCIAL
# Mini interprete para un sistema de notas, con las etapas posteriores al
# analisis sintactico.
#
# ETAPAS QUE RECORRE ESTE ARCHIVO
#
#   1  Analisis lexico          el texto fuente se parte en tokens
#   2  Analisis sintactico      los tokens se agrupan en un arbol (AST)
#   3  Analisis semantico       tabla de simbolos, tipos y errores E01 a E12
#   4  Representacion interm.   codigo de tres direcciones y cuadruplas
#   5  Optimizacion             las cinco tecnicas obligatorias
#   6  Comparacion              original contra optimizado, con porcentaje
#   7  Python bytecode          SOLO desde las cuadruplas optimizadas
#   8  Interprete del arbol     ejecucion de referencia para contrastar
#
# CATALOGO DE ERRORES SEMANTICOS
#
#   E01  Variable no declarada, se usa antes de asignarle un valor
#   E02  Operacion aritmetica entre tipos incompatibles
#   E03  Division entre cero
#   E04  Comparacion entre tipos incompatibles
#   E05  Operador de orden aplicado a un tipo que no se ordena
#   E06  Operacion aritmetica sobre un texto
#   E07  Asignacion de un tipo distinto al que ya tenia la variable
#   E08  La condicion no produce un valor logico
#   E09  El bucle MIENTRAS no modifica su condicion, no termina nunca
#   E10  Se imprime una variable que no esta definida
#   E11  Signo negativo aplicado a un texto
#   E12  Division cuyo divisor es una variable con valor cero conocido
#
#   A01  Comparacion entre dos literales, la rama queda decidida de antemano
#   A02  Una variable se compara consigo misma
#   A03  Igualdad entre decimales, la precision del punto flotante puede fallar
#   A04  Una variable se asigna y nunca se vuelve a leer
#   A05  Una variable puede no tener valor, segun el camino que se ejecute
#
# Los errores impiden continuar. Las advertencias no.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# PARTE 1 - ANALISIS LEXICO
# ---------------------------------------------------------------------------

reservadas = {
    'INICIO': 'INICIO',
    'FIN': 'FIN',
    'MIENTRAS': 'MIENTRAS',
    'SI': 'SI',
    'SINO': 'SINO',
    'imprimir': 'IMPRIMIR',
    'IMPRIMIR': 'IMPRIMIR'
}

tokens = (
    'INICIO', 'FIN', 'MIENTRAS', 'SI', 'SINO', 'IMPRIMIR',
    'IDENTIFICADOR', 'ENTERO', 'DECIMAL', 'CADENA',
    'ASIGNACION',
    'IGUAL', 'DIFERENTE', 'MAYOR', 'MENOR', 'MAYOR_IGUAL', 'MENOR_IGUAL',
    'SUMA', 'RESTA', 'MULTIPLICACION', 'DIVISION',
    'PARENTESIS_IZQ', 'PARENTESIS_DER',
    'LLAVE_IZQ', 'LLAVE_DER',
    'PUNTO_COMA'
)

# PLY ordena estas reglas de la expresion mas larga a la mas corta, asi que
# '==' se reconoce antes que '=' y '>=' antes que '>'.

t_SUMA           = r'\+'
t_RESTA          = r'-'
t_MULTIPLICACION = r'\*'
t_DIVISION       = r'/'
t_IGUAL          = r'=='
t_DIFERENTE      = r'!='
t_MAYOR_IGUAL    = r'>='
t_MENOR_IGUAL    = r'<='
t_MAYOR          = r'>'
t_MENOR          = r'<'
t_ASIGNACION     = r'='
t_PARENTESIS_IZQ = r'\('
t_PARENTESIS_DER = r'\)'
t_LLAVE_IZQ      = r'\{'
t_LLAVE_DER      = r'\}'
t_PUNTO_COMA     = r';'
t_ignore = ' \t\r'


def t_CADENA(t):
    r'"[^"\n]*"'
    # Se guarda el contenido sin las comillas, que son solo delimitadores.
    t.value = t.value[1:-1]
    return t


# El decimal va primero, si no "15.5" se leeria como el entero 15 seguido
# de un punto suelto.

def t_DECIMAL(t):
    r'[0-9]+\.[0-9]+'
    valor = float(t.value)
    if math.isinf(valor):
        global hubo_error
        hubo_error = True
        print(f"   Error lexico en la linea {t.lineno} -> el numero decimal "
              f"es demasiado grande")
        valor = 0.0
    t.value = valor
    return t


def t_ENTERO(t):
    r'[0-9]+'
    t.value = int(t.value)
    return t


def t_IDENTIFICADOR(t):
    r'[a-zA-Z_][a-zA-Z_0-9]*'
    # Lex reconoce el lexema como identificador y despues se consulta el
    # diccionario, que es lo que decide el tipo final del token.
    t.type = reservadas.get(t.value, 'IDENTIFICADOR')
    return t


def t_COMENTARIO(t):
    r'//[^\n]*'
    pass


def t_NUEVA_LINEA(t):
    r'\n+'
    t.lexer.lineno += len(t.value)


def t_error(t):
    global hubo_error
    hubo_error = True
    print(f"   Error lexico en la linea {t.lineno} -> el caracter "
          f"'{t.value[0]}' no pertenece al lenguaje")
    t.lexer.skip(1)


lexer = lex.lex()


# ---------------------------------------------------------------------------
# PARTE 2 - ANALISIS SINTACTICO
# ---------------------------------------------------------------------------
# Cada nodo guarda la linea en la que aparecio. Esa linea es la que despues
# citan los mensajes del analisis semantico.

class Number:
    def __init__(self, value, linea=0):
        self.value = value
        self.linea = linea


class String:
    def __init__(self, value, linea=0):
        self.value = value
        self.linea = linea


class Variable:
    def __init__(self, name, linea=0):
        self.name = name
        self.linea = linea


class BinOp:
    def __init__(self, left, op, right, linea=0):
        self.left = left
        self.op = op
        self.right = right
        self.linea = linea


class UnaryOp:
    def __init__(self, op, operand, linea=0):
        self.op = op
        self.operand = operand
        self.linea = linea


class Compare:
    def __init__(self, left, op, right, linea=0):
        self.left = left
        self.op = op
        self.right = right
        self.linea = linea


class Assign:
    def __init__(self, var, expr, linea=0):
        self.var = var
        self.expr = expr
        self.linea = linea


class PrintStatement:
    def __init__(self, expr, linea=0):
        self.expr = expr
        self.linea = linea


class IfStatement:
    def __init__(self, condition, if_body, else_body=None, linea=0):
        self.condition = condition
        self.if_body = if_body
        self.else_body = else_body
        self.linea = linea


class WhileStatement:
    def __init__(self, condition, body, linea=0):
        self.condition = condition
        self.body = body
        self.linea = linea


# PRECEDENCIA
# UMENOS es un token ficticio que solo sirve para darle a la resta unaria
# la prioridad mas alta.

precedence = (
    ('left', 'SUMA', 'RESTA'),
    ('left', 'MULTIPLICACION', 'DIVISION'),
    ('right', 'UMENOS'),
)


# PROGRAMA COMPLETO

def p_programa(p):
    'programa : INICIO instrucciones FIN'
    p[0] = p[2]


def p_programa_vacio(p):
    'programa : INICIO FIN'
    p[0] = []


# LISTA DE INSTRUCCIONES

def p_instrucciones_multiple(p):
    'instrucciones : instrucciones instruccion'
    p[0] = p[1] + [p[2]]


def p_instrucciones_simple(p):
    'instrucciones : instruccion'
    p[0] = [p[1]]


# ASIGNACION

def p_instruccion_asignacion(p):
    'instruccion : IDENTIFICADOR ASIGNACION expresion PUNTO_COMA'
    p[0] = Assign(Variable(p[1], p.lineno(1)), p[3], p.lineno(1))


# IMPRIMIR

def p_instruccion_imprimir(p):
    'instruccion : IMPRIMIR PARENTESIS_IZQ expresion PARENTESIS_DER PUNTO_COMA'
    p[0] = PrintStatement(p[3], p.lineno(1))


# SI

def p_instruccion_si(p):
    ('instruccion : SI PARENTESIS_IZQ condicion PARENTESIS_DER '
     'LLAVE_IZQ instrucciones LLAVE_DER')
    p[0] = IfStatement(p[3], p[6], None, p.lineno(1))


# SI - SINO

def p_instruccion_si_sino(p):
    ('instruccion : SI PARENTESIS_IZQ condicion PARENTESIS_DER '
     'LLAVE_IZQ instrucciones LLAVE_DER '
     'SINO LLAVE_IZQ instrucciones LLAVE_DER')
    p[0] = IfStatement(p[3], p[6], p[10], p.lineno(1))


# MIENTRAS
# La condicion y el bloque se guardan juntos, el bloque todavia no se toca,
# por eso despues se lo puede recorrer varias veces.

def p_instruccion_mientras(p):
    ('instruccion : MIENTRAS PARENTESIS_IZQ condicion PARENTESIS_DER '
     'LLAVE_IZQ instrucciones LLAVE_DER')
    p[0] = WhileStatement(p[3], p[6], p.lineno(1))


# EXPRESIONES ARITMETICAS

def p_expresion_binaria(p):
    '''expresion : expresion SUMA expresion
                 | expresion RESTA expresion
                 | expresion MULTIPLICACION expresion
                 | expresion DIVISION expresion'''
    p[0] = BinOp(p[1], p[2], p[3], p.lineno(2))


def p_expresion_negativa(p):
    'expresion : RESTA expresion %prec UMENOS'
    p[0] = UnaryOp('-', p[2], p.lineno(1))


def p_expresion_parentesis(p):
    'expresion : PARENTESIS_IZQ expresion PARENTESIS_DER'
    p[0] = p[2]


def p_expresion_entero(p):
    'expresion : ENTERO'
    p[0] = Number(p[1], p.lineno(1))


def p_expresion_decimal(p):
    'expresion : DECIMAL'
    p[0] = Number(p[1], p.lineno(1))


def p_expresion_cadena(p):
    'expresion : CADENA'
    p[0] = String(p[1], p.lineno(1))


def p_expresion_identificador(p):
    'expresion : IDENTIFICADOR'
    p[0] = Variable(p[1], p.lineno(1))


# CONDICIONES

def p_condicion(p):
    '''condicion : expresion IGUAL expresion
                 | expresion DIFERENTE expresion
                 | expresion MAYOR expresion
                 | expresion MENOR expresion
                 | expresion MAYOR_IGUAL expresion
                 | expresion MENOR_IGUAL expresion'''
    p[0] = Compare(p[1], p[2], p[3], p.lineno(2))


def p_error(p):
    global hubo_error
    hubo_error = True
    if p:
        print(f"   Error sintactico en la linea {p.lineno} -> no se esperaba "
              f"'{p.value}' (token {p.type})")
    else:
        print("   Error sintactico -> el programa termina antes de lo "
              "esperado, revisa si falta un punto y coma, una llave de "
              "cierre o la palabra FIN")


# debug genera parser.out con los estados LALR y avisa de los conflictos.
parser = yacc.yacc(debug=True, write_tables=True)

hubo_error = False


# ---------------------------------------------------------------------------
# PARTE 3 - ANALISIS SEMANTICO Y TABLA DE SIMBOLOS   (etapa 1 del enunciado)
# ---------------------------------------------------------------------------
# El analisis semantico recorre el AST en una pasada propia, separada de la
# ejecucion. Calcula TIPOS, no valores, y por eso puede revisar el programa
# completo y reportar todos los errores de una sola vez en lugar de morir
# en el primero.
#
# La tabla de simbolos guarda, por cada identificador, el tipo que tiene, la
# linea en la que se declaro, cuantas veces se leyo y, cuando se puede saber
# sin ejecutar, su valor constante. Ese valor es el que permite detectar la
# division entre una variable que vale cero.

tabla_simbolos = {}

# Nombres que tienen valor seguro en el punto que se esta revisando, sin
# importar por que camino se haya llegado. La tabla de simbolos guarda todos
# los nombres vistos, este conjunto solo los que ya recibieron un valor.
con_valor_seguro = set()

errores = []
advertencias = []

NUMERICOS = ('entero', 'decimal')
ORDEN = ('>', '>=', '<', '<=')


def error(codigo, linea, mensaje):
    errores.append(f"[{codigo}] linea {linea}: {mensaje}")


def advertencia(codigo, linea, mensaje):
    advertencias.append(f"[{codigo}] linea {linea}: {mensaje}")


def tipo_de_literal(valor):
    if isinstance(valor, bool):
        return 'logico'
    if isinstance(valor, int):
        return 'entero'
    if isinstance(valor, float):
        return 'decimal'
    return 'texto'


def declarar(nombre, tipo, linea, valor=None):
    simbolo = tabla_simbolos.setdefault(
        nombre, {'tipo': tipo, 'linea': linea, 'lecturas': 0, 'valor': None})
    simbolo['tipo'] = tipo
    simbolo['valor'] = valor
    con_valor_seguro.add(nombre)


def guardar_estado():
    """Lo que se sabe de cada variable en este punto del programa."""
    return ({n: (s['tipo'], s['valor']) for n, s in tabla_simbolos.items()},
            set(con_valor_seguro))


def restaurar_estado(estado):
    """Vuelve a lo que se sabia antes de entrar a una rama. Los nombres que
    la rama agrego siguen en la tabla, pero sin valor conocido."""
    conocidos, seguros = estado
    for nombre, simbolo in tabla_simbolos.items():
        if nombre in conocidos:
            simbolo['tipo'], simbolo['valor'] = conocidos[nombre]
        else:
            simbolo['valor'] = None
    con_valor_seguro.clear()
    con_valor_seguro.update(seguros)


def unir_con(otro):
    """Junta el camino actual con otro que llega al mismo punto. Un valor
    solo se conserva si es el mismo por los dos caminos."""
    conocidos, seguros = otro
    for nombre, simbolo in tabla_simbolos.items():
        tipo, valor = conocidos.get(nombre, (simbolo['tipo'], None))
        if valor is None or simbolo['valor'] is None \
                or type(valor) is not type(simbolo['valor']) \
                or valor != simbolo['valor']:
            simbolo['valor'] = None
        if {tipo, simbolo['tipo']} == {'entero', 'decimal'}:
            simbolo['tipo'] = 'decimal'
    con_valor_seguro.intersection_update(seguros)


def nombres_de(node):
    """Identificadores que aparecen dentro de una expresion."""
    if isinstance(node, Variable):
        return {node.name}
    if isinstance(node, (BinOp, Compare)):
        return nombres_de(node.left) | nombres_de(node.right)
    if isinstance(node, UnaryOp):
        return nombres_de(node.operand)
    return set()


def nombres_asignados(instrucciones):
    """Identificadores que reciben un valor dentro de un bloque."""
    encontrados = set()
    for nodo in instrucciones:
        if isinstance(nodo, Assign):
            encontrados.add(nodo.var.name)
        elif isinstance(nodo, IfStatement):
            encontrados |= nombres_asignados(nodo.if_body)
            if nodo.else_body:
                encontrados |= nombres_asignados(nodo.else_body)
        elif isinstance(nodo, WhileStatement):
            encontrados |= nombres_asignados(nodo.body)
    return encontrados


def nombres_del_programa(instrucciones):
    """Todos los identificadores, tanto los que se leen como los que se
    escriben."""
    nombres = nombres_asignados(instrucciones)
    for nodo in instrucciones:
        if isinstance(nodo, (Assign, PrintStatement)):
            nombres |= nombres_de(nodo.expr)
        elif isinstance(nodo, IfStatement):
            nombres |= nombres_de(nodo.condition)
            nombres |= nombres_del_programa(nodo.if_body)
            nombres |= nombres_del_programa(nodo.else_body or [])
        elif isinstance(nodo, WhileStatement):
            nombres |= nombres_de(nodo.condition)
            nombres |= nombres_del_programa(nodo.body)
    return nombres


def valor_constante(node):
    """Valor de la expresion cuando se puede saber sin ejecutar."""
    if isinstance(node, Number):
        return node.value
    if isinstance(node, String):
        return node.value
    if isinstance(node, Variable):
        simbolo = tabla_simbolos.get(node.name)
        return simbolo['valor'] if simbolo else None
    return None


def revisar_expresion(node):
    """Devuelve el tipo de la expresion y acumula los errores encontrados."""

    if isinstance(node, Number):
        return tipo_de_literal(node.value)

    if isinstance(node, String):
        return 'texto'

    if isinstance(node, Variable):
        if node.name not in tabla_simbolos:
            # E01
            error('E01', node.linea,
                  f"la variable '{node.name}' se usa antes de recibir "
                  f"ningun valor")
            return 'desconocido'
        if node.name not in con_valor_seguro:
            # A05. Es advertencia y no error, porque el programa puede estar
            # bien si el camino que se ejecuta si le da un valor.
            advertencia('A05', node.linea,
                        f"'{node.name}' puede no tener valor, solo lo recibe "
                        f"dentro de un SI o de un MIENTRAS")
        tabla_simbolos[node.name]['lecturas'] += 1
        return tabla_simbolos[node.name]['tipo']

    if isinstance(node, UnaryOp):
        tipo = revisar_expresion(node.operand)
        if tipo == 'texto':
            # E11
            error('E11', node.linea,
                  "el signo negativo no se puede aplicar a un texto")
            return 'desconocido'
        return tipo

    if isinstance(node, BinOp):
        izquierda = revisar_expresion(node.left)
        derecha = revisar_expresion(node.right)

        if 'desconocido' in (izquierda, derecha):
            return 'desconocido'

        hay_texto = 'texto' in (izquierda, derecha)

        if hay_texto and izquierda != derecha:
            # E02
            error('E02', node.linea,
                  f"no se puede aplicar '{node.op}' entre {izquierda} y "
                  f"{derecha}")
            return 'desconocido'

        if hay_texto:
            # Dos textos. Lo unico que tiene sentido es concatenar con '+'.
            if node.op == '+':
                return 'texto'
            # E06
            error('E06', node.linea,
                  f"el operador '{node.op}' no se puede aplicar entre dos "
                  f"textos, solo '+' concatena")
            return 'desconocido'

        if node.op == '/':
            divisor = valor_constante(node.right)
            if isinstance(node.right, Number) and node.right.value == 0:
                # E03
                error('E03', node.linea, "division entre cero")
                return 'desconocido'
            if divisor == 0 and isinstance(node.right, Variable):
                # E12
                error('E12', node.linea,
                      f"el divisor '{node.right.name}' tiene el valor cero")
                return 'desconocido'
            return 'decimal'

        if 'decimal' in (izquierda, derecha):
            return 'decimal'
        return 'entero'

    if isinstance(node, Compare):
        izquierda = revisar_expresion(node.left)
        derecha = revisar_expresion(node.right)

        if 'desconocido' in (izquierda, derecha):
            return 'logico'

        numericos = izquierda in NUMERICOS and derecha in NUMERICOS
        mismo_tipo = izquierda == derecha

        if node.op in ORDEN:
            # E05. Solo los numeros tienen un orden definido. Preguntar si un
            # texto es mayor que otro no significa nada en este lenguaje.
            if not numericos:
                error('E05', node.linea,
                      f"el operador '{node.op}' no se puede aplicar a "
                      f"{izquierda}, solo los numeros se ordenan")
        else:
            # E04. La igualdad exige el mismo tipo, o bien dos numeros,
            # porque entero y decimal se comparan entre si.
            if not (numericos or mismo_tipo):
                error('E04', node.linea,
                      f"no se puede comparar {izquierda} con {derecha}")

            # A03
            if 'decimal' in (izquierda, derecha):
                advertencia('A03', node.linea,
                            "igualdad entre decimales, la precision del "
                            "punto flotante puede dar un resultado inesperado")

        # A01. Si los dos lados son literales, la rama ya esta decidida.
        if isinstance(node.left, (Number, String)) \
                and isinstance(node.right, (Number, String)):
            advertencia('A01', node.linea,
                        "la comparacion no depende de ninguna variable, "
                        "la rama queda decidida desde el analisis")

        # A02
        if isinstance(node.left, Variable) and isinstance(node.right, Variable) \
                and node.left.name == node.right.name:
            siempre = ('verdadero' if node.op in ('==', '>=', '<=')
                       else 'falso')
            advertencia('A02', node.linea,
                        f"'{node.left.name}' se compara consigo misma, "
                        f"el resultado es siempre {siempre}")

        return 'logico'

    return 'desconocido'


def revisar_condicion(node, linea, estructura):
    """La condicion de un SI o de un MIENTRAS debe dar verdadero o falso."""
    tipo = revisar_expresion(node)
    if tipo not in ('logico', 'desconocido'):
        # E08
        error('E08', linea,
              f"la condicion del {estructura} es de tipo {tipo} y deberia "
              f"ser una comparacion")
    return tipo


def revisar_instruccion(node):

    if isinstance(node, Assign):
        tipo = revisar_expresion(node.expr)
        nombre = node.var.name

        # E07. Pasar de numero a texto, o al reves, cambia el significado de
        # la variable. Entre entero y decimal no se avisa, porque un entero
        # cabe en un decimal.
        if nombre in tabla_simbolos:
            anterior = tabla_simbolos[nombre]['tipo']
            cambia = ((anterior == 'texto') != (tipo == 'texto'))
            if cambia and 'desconocido' not in (anterior, tipo):
                error('E07', node.linea,
                      f"'{nombre}' era de tipo {anterior} y se le asigna "
                      f"{tipo}")

        declarar(nombre, tipo, node.linea, valor_constante(node.expr))
        return

    if isinstance(node, PrintStatement):
        tipo = revisar_expresion(node.expr)
        if tipo == 'desconocido':
            # E10
            error('E10', node.linea,
                  "imprimir recibe una expresion que no se pudo resolver")
        return

    if isinstance(node, IfStatement):
        revisar_condicion(node.condition, node.linea, 'SI')

        # Cada rama parte de lo que se sabia antes del SI. Al salir solo queda
        # lo que es cierto por las dos, si no, un cero asignado en una rama
        # pareceria seguro y se rechazarian programas correctos.
        antes = guardar_estado()
        for instruccion in node.if_body:
            revisar_instruccion(instruccion)
        despues_del_si = guardar_estado()

        restaurar_estado(antes)
        for instruccion in node.else_body or []:
            revisar_instruccion(instruccion)
        unir_con(despues_del_si)
        return

    if isinstance(node, WhileStatement):
        revisar_condicion(node.condition, node.linea, 'MIENTRAS')
        antes = guardar_estado()

        # E09. Si el cuerpo no toca ninguna variable de la condicion, el
        # bucle no puede terminar. Se detecta sin ejecutar nada.
        de_la_condicion = nombres_de(node.condition)
        del_cuerpo = nombres_asignados(node.body)
        if de_la_condicion and not (de_la_condicion & del_cuerpo):
            error('E09', node.linea,
                  f"el MIENTRAS no modifica "
                  f"{' ni '.join(sorted(de_la_condicion))}, "
                  f"su condicion nunca cambia y el bucle no termina")

        # Dentro del bucle una variable puede leerse en la segunda vuelta
        # aunque se asigne al final del cuerpo. Por eso el cuerpo se recorre
        # dos veces, la primera en silencio solo para registrar los nombres.
        guardados = (list(errores), list(advertencias))
        for instruccion in node.body:
            revisar_instruccion(instruccion)
        errores[:] = guardados[0]
        advertencias[:] = guardados[1]

        # Lo que el cuerpo modifica no tiene un valor conocido al empezar una
        # vuelta, porque depende de cuantas se hayan dado.
        unir_con(antes)
        antes = guardar_estado()

        for instruccion in node.body:
            revisar_instruccion(instruccion)

        # El cuerpo puede no ejecutarse ninguna vez.
        unir_con(antes)
        return


def analizar_semantica(ast):
    """Recorre el programa completo y devuelve la lista de errores."""
    tabla_simbolos.clear()
    con_valor_seguro.clear()
    errores.clear()
    advertencias.clear()

    for instruccion in ast:
        revisar_instruccion(instruccion)

    # A04. Una variable que recibe un valor y nunca se lee no aporta nada.
    for nombre, simbolo in tabla_simbolos.items():
        if simbolo['lecturas'] == 0:
            advertencia('A04', simbolo['linea'],
                        f"'{nombre}' recibe un valor y nunca se vuelve a leer")

    return errores


def mostrar_tabla_simbolos():
    if not tabla_simbolos:
        return
    print("\nTABLA DE SIMBOLOS")
    print(f"   {'NOMBRE':<12}{'TIPO':<10}{'LINEA':<8}{'LECTURAS':<10}"
          f"{'VALOR CONOCIDO'}")
    for nombre, s in tabla_simbolos.items():
        valor = '-' if s['valor'] is None else repr(s['valor'])
        print(f"   {nombre:<12}{s['tipo']:<10}{s['linea']:<8}"
              f"{s['lecturas']:<10}{valor}")


def print_ast(node, indent=0):
    espacio = '  ' * indent

    if isinstance(node, list):
        print(espacio + "Programa")
        for instruccion in node:
            print_ast(instruccion, indent + 1)

    elif isinstance(node, Assign):
        print(espacio + f"Asignacion ({node.var.name})")
        print_ast(node.expr, indent + 1)

    elif isinstance(node, PrintStatement):
        print(espacio + "Imprimir")
        print_ast(node.expr, indent + 1)

    elif isinstance(node, IfStatement):
        print(espacio + "SI")
        print(espacio + "  Condicion")
        print_ast(node.condition, indent + 2)
        print(espacio + "  Entonces")
        for instruccion in node.if_body:
            print_ast(instruccion, indent + 2)
        if node.else_body:
            print(espacio + "  SINO")
            for instruccion in node.else_body:
                print_ast(instruccion, indent + 2)

    elif isinstance(node, WhileStatement):
        print(espacio + "MIENTRAS")
        print(espacio + "  Condicion")
        print_ast(node.condition, indent + 2)
        print(espacio + "  Cuerpo")
        for instruccion in node.body:
            print_ast(instruccion, indent + 2)

    elif isinstance(node, Compare):
        print(espacio + f"Comparacion ({node.op})")
        print_ast(node.left, indent + 1)
        print_ast(node.right, indent + 1)

    elif isinstance(node, BinOp):
        print(espacio + f"Operacion ({node.op})")
        print_ast(node.left, indent + 1)
        print_ast(node.right, indent + 1)

    elif isinstance(node, UnaryOp):
        print(espacio + f"Negativo ({node.op})")
        print_ast(node.operand, indent + 1)

    elif isinstance(node, Variable):
        print(espacio + f"Variable ({node.name})")

    elif isinstance(node, String):
        print(espacio + f"Texto (\"{node.value}\")")

    elif isinstance(node, Number):
        print(espacio + f"Numero ({node.value})")


# ---------------------------------------------------------------------------
# PARTE 4 - REPRESENTACION INTERMEDIA, TAC Y CUADRUPLAS   (etapa 2)
# ---------------------------------------------------------------------------
# El AST ya es una representacion intermedia, pero de alto nivel. Aqui baja a
# una segunda representacion, el codigo de tres direcciones, que es una
# secuencia plana de instrucciones parecidas a ensamblador.
#
# Convencion de la cuadrupla, la del enunciado.
#
#       (operador, argumento1, argumento2, destino)
#
# La generacion se hace en una PASADA SEPARADA sobre el AST, igual que el
# analisis semantico, y no dentro de las reglas de Yacc. Es lo que permite
# emitir las etiquetas en el orden correcto, porque en un analizador
# ascendente los bloques se reducen antes que la regla que los gobierna y
# sus instrucciones saldrian antes que los saltos.
#
# El MIENTRAS es el caso que obliga a ese orden. Su etiqueta de entrada va
# ANTES de evaluar la condicion, porque al final del cuerpo hay que saltar
# hacia atras para volver a comprobarla.
#
#       L1:                      <- entrada del bucle
#           t1 = continuar == 1
#           if t1 goto L2
#           goto L3
#       L2:
#           ...cuerpo...
#           goto L1              <- vuelve a evaluar la condicion
#       L3:                      <- salida


ARITMETICOS = {'+': lambda a, b: a + b,
               '-': lambda a, b: a - b,
               '*': lambda a, b: a * b,
               '/': lambda a, b: a / b if b != 0 else None}

RELACIONALES = {'>': lambda a, b: a > b, '>=': lambda a, b: a >= b,
                '<': lambda a, b: a < b, '<=': lambda a, b: a <= b,
                '==': lambda a, b: a == b, '!=': lambda a, b: a != b}


# LIMITES
# Un numero o un texto que crece sin control dentro de un MIENTRAS puede
# agotar la memoria antes de que se llegue al limite de vueltas.

BITS_MAXIMOS = 14000
LARGO_MAXIMO = 1000000


def calcular(op, izquierda, derecha):
    """Unica forma de operar dos valores. La usan el plegado, el interprete
    del arbol y la maquina de cuadruplas, para que los tres coincidan."""
    if op == '/' and derecha == 0:
        raise ZeroDivisionError("division entre cero")

    if op == '*' and isinstance(izquierda, int) and isinstance(derecha, int) \
            and izquierda.bit_length() + derecha.bit_length() \
            > BITS_MAXIMOS + 1:
        raise OverflowError("el resultado es un numero demasiado grande")

    try:
        resultado = ARITMETICOS[op](izquierda, derecha)
    except OverflowError:
        raise OverflowError(
            "el resultado es un numero demasiado grande") from None

    if isinstance(resultado, float) and not math.isfinite(resultado):
        raise OverflowError("el resultado es un numero demasiado grande")
    if isinstance(resultado, int) and resultado.bit_length() > BITS_MAXIMOS:
        raise OverflowError("el resultado es un numero demasiado grande")
    if isinstance(resultado, str) and len(resultado) > LARGO_MAXIMO:
        raise OverflowError("el texto resultante es demasiado largo")
    return resultado


NUMERO = re.compile(r'-?\d+(\.\d+)?([eE][+-]?\d+)?')


def leer_literal(direccion):
    """Dice si una direccion es un literal y, de serlo, su valor. Python
    escribe los decimales muy pequenos o muy grandes con exponente, 1e-05,
    asi que esa forma tambien cuenta como numero."""
    if direccion is None:
        return False, None
    texto = str(direccion)

    # Texto, que en las cuadruplas viaja entre comillas
    if len(texto) >= 2 and texto[0] == '"' and texto[-1] == '"':
        return True, texto[1:-1]
    if texto in ('verdadero', 'falso'):
        return True, texto == 'verdadero'
    if NUMERO.fullmatch(texto):
        es_decimal = any(letra in texto for letra in '.eE')
        return True, float(texto) if es_decimal else int(texto)
    return False, None


class Cuarteto:
    """Una instruccion de tres direcciones guardada en cuatro campos."""

    def __init__(self, op, arg1=None, arg2=None, resultado=None):
        self.op = op
        self.arg1 = arg1
        self.arg2 = arg2
        self.resultado = resultado

    def texto(self):
        """Forma legible, la que se parece a ensamblador."""
        op = self.op
        if op == '=':
            return f"{self.resultado} = {self.arg1}"
        if op in ARITMETICOS or op in RELACIONALES:
            return f"{self.resultado} = {self.arg1} {op} {self.arg2}"
        if op == 'ifFalse':
            return f"ifFalse {self.arg1} goto {self.resultado}"
        if op == 'goto':
            return f"goto {self.resultado}"
        if op == 'label':
            return f"{self.resultado}:"
        if op == 'print':
            return f"print {self.arg1}"
        return f"{op} {self.arg1} {self.arg2} {self.resultado}"

    def tupla(self):
        """La cuadrupla tal cual, para la tabla del enunciado."""
        return (self.op, self.arg1, self.arg2, self.resultado)


def es_temporal(nombre):
    """Un temporal es la letra t seguida solo de digitos. Comprobarlo asi
    evita confundir una variable del programa llamada total o tasa."""
    texto = str(nombre)
    return len(texto) > 1 and texto[0] == 't' and texto[1:].isdigit()


def es_reservado(nombre):
    """Nombres que el lenguaje permite pero que las etapas siguientes ya usan
    para otra cosa: los temporales, los valores logicos, las palabras de
    Python y los nombres propios del codigo generado."""
    return (es_temporal(nombre)
            or nombre in ('verdadero', 'falso', 'print', '_bloque')
            or nombre.startswith('__')
            or keyword.iskeyword(nombre))


class GeneradorTAC:
    """Genera el codigo de tres direcciones recorriendo el AST."""

    def __init__(self):
        self.reiniciar()

    def reiniciar(self):
        self.contador_temporales = 0
        self.contador_etiquetas = 0
        self.cuadruplas = []
        self.etiquetas = {}
        self.renombradas = {}

    def preparar_nombres(self, ast):
        """Una variable del programa que se llame t1 se confundiria con el
        temporal t1. A esas, y solo a esas, se les agrega un guion bajo."""
        usados = nombres_del_programa(ast)
        ocupados = set(usados)
        for nombre in sorted(usados):
            if es_reservado(nombre):
                # Los nombres con dos guiones bajos al inicio son de Python,
                # agregarles algo al final no alcanza.
                nuevo = ('v' + nombre if nombre.startswith('__')
                         else nombre + '_')
                while nuevo in ocupados:
                    nuevo += '_'
                ocupados.add(nuevo)
                self.renombradas[nombre] = nuevo

    def direccion_de(self, nombre):
        return self.renombradas.get(nombre, nombre)

    def nuevo_temporal(self):
        self.contador_temporales += 1
        return f"t{self.contador_temporales}"

    def nueva_etiqueta(self):
        self.contador_etiquetas += 1
        return f"L{self.contador_etiquetas}"

    def emitir(self, op, arg1=None, arg2=None, resultado=None):
        """Guarda la instruccion y devuelve la posicion que ocupa.

        Al guardar una etiqueta se anota en que linea quedo. Esa tabla es la
        que convierte un salto en una posicion concreta, de modo que ningun
        goto pueda apuntar a un lugar que no existe.
        """
        if op == 'label':
            if resultado in self.etiquetas:
                raise RuntimeError(
                    f"la etiqueta {resultado} se definio dos veces")
            self.etiquetas[resultado] = len(self.cuadruplas)

        self.cuadruplas.append(Cuarteto(op, arg1, arg2, resultado))
        return len(self.cuadruplas) - 1

    def verificar(self):
        """Comprueba que todo salto tenga una etiqueta donde caer."""
        sueltos = sorted({c.resultado for c in self.cuadruplas
                          if c.op in ('goto', 'ifFalse')
                          and c.resultado not in self.etiquetas})
        if sueltos:
            raise RuntimeError("hay saltos sin destino, " + ', '.join(sueltos))
        return True

    # RECORRIDO DE EXPRESIONES
    # Cada visita devuelve la direccion donde quedo el valor, que puede ser
    # un literal, el nombre de una variable o el nombre de un temporal.

    def generar_expresion(self, node):

        if isinstance(node, Number):
            return str(node.value)

        if isinstance(node, String):
            return f'"{node.value}"'

        if isinstance(node, Variable):
            return self.direccion_de(node.name)

        if isinstance(node, UnaryOp):
            operando = self.generar_expresion(node.operand)
            temporal = self.nuevo_temporal()
            # El signo negativo se traduce como una resta contra cero, que es
            # una operacion de tres direcciones como cualquier otra.
            self.emitir('-', '0', operando, temporal)
            return temporal

        if isinstance(node, (BinOp, Compare)):
            izquierda = self.generar_expresion(node.left)
            derecha = self.generar_expresion(node.right)
            temporal = self.nuevo_temporal()
            self.emitir(node.op, izquierda, derecha, temporal)
            return temporal

        raise TypeError("no hay traduccion a tres direcciones para "
                        f"{type(node).__name__}")

    # RECORRIDO DE INSTRUCCIONES

    def generar_instruccion(self, node):

        if isinstance(node, Assign):
            direccion = self.generar_expresion(node.expr)
            self.emitir('=', direccion, None,
                        self.direccion_de(node.var.name))
            return

        if isinstance(node, PrintStatement):
            direccion = self.generar_expresion(node.expr)
            self.emitir('print', direccion)
            return

        if isinstance(node, IfStatement):
            condicion = self.generar_expresion(node.condition)

            etiqueta_falsa = self.nueva_etiqueta()

            # Primero el salto y despues las ramas. Si fuera al reves, las
            # dos ramas se ejecutarian siempre y las etiquetas no
            # gobernarian nada.
            #
            # El salto se emite con ifFalse, que salta cuando la condicion
            # NO se cumple. Asi la rama verdadera queda en la instruccion
            # siguiente, sin etiqueta propia y sin un goto de salida.
            self.emitir('ifFalse', condicion, None, etiqueta_falsa)

            for instruccion in node.if_body:
                self.generar_instruccion(instruccion)

            if node.else_body:
                etiqueta_fin = self.nueva_etiqueta()
                self.emitir('goto', None, None, etiqueta_fin)
                self.emitir('label', None, None, etiqueta_falsa)
                for instruccion in node.else_body:
                    self.generar_instruccion(instruccion)
                self.emitir('label', None, None, etiqueta_fin)
            else:
                self.emitir('label', None, None, etiqueta_falsa)
            return

        if isinstance(node, WhileStatement):
            etiqueta_inicio = self.nueva_etiqueta()
            etiqueta_salida = self.nueva_etiqueta()

            # La etiqueta de entrada va antes de la condicion, porque el
            # cierre del cuerpo tiene que volver aqui a reevaluarla.
            self.emitir('label', None, None, etiqueta_inicio)
            condicion = self.generar_expresion(node.condition)
            self.emitir('ifFalse', condicion, None, etiqueta_salida)

            for instruccion in node.body:
                self.generar_instruccion(instruccion)
            self.emitir('goto', None, None, etiqueta_inicio)

            self.emitir('label', None, None, etiqueta_salida)
            return

        raise TypeError("no hay traduccion a tres direcciones para "
                        f"{type(node).__name__}")

    def generar_programa(self, ast):
        self.reiniciar()
        self.preparar_nombres(ast)
        for instruccion in ast:
            self.generar_instruccion(instruccion)
        self.verificar()
        return self.cuadruplas


# LAS DOS VISTAS DEL MISMO CODIGO

def imprimir_tac(cuadruplas, titulo="CODIGO DE TRES DIRECCIONES"):
    """Una instruccion por linea, con el numero que ocupa. Ese numero es al
    que apuntan los saltos y las etiquetas."""
    print(f"\n{titulo}")
    for numero, c in enumerate(cuadruplas, start=1):
        print(f"{numero:02d}. {c.texto()}")


def imprimir_cuadruplas(cuadruplas, titulo="CUADRUPLAS"):
    """Los cuatro campos en tabla, la forma del enunciado."""
    print(f"\n{titulo}")
    print(f"   {'N':<5}{'OPERADOR':<12}{'ARGUMENTO 1':<16}"
          f"{'ARGUMENTO 2':<16}{'DESTINO'}")
    for numero, c in enumerate(cuadruplas, start=1):
        op, a1, a2, destino = c.tupla()
        a1 = '-' if a1 is None else str(a1)
        a2 = '-' if a2 is None else str(a2)
        destino = '-' if destino is None else str(destino)
        print(f"   {numero:<5}{op:<12}{a1:<16}{a2:<16}{destino}")


# ---------------------------------------------------------------------------
# PARTE 5 - OPTIMIZACION DE CODIGO   (etapa 3)
# ---------------------------------------------------------------------------
# Modulo independiente. Recibe las cuadruplas originales y devuelve una lista
# nueva de cuadruplas optimizadas, sin tocar la de entrada.
#
# La optimizacion se aplica al CODIGO INTERMEDIO, no al texto fuente ni al
# codigo objeto. Ahi el actor es el compilador y el codigo todavia no depende
# de ninguna maquina concreta, asi que es una optimizacion INDEPENDIENTE DE
# LA MAQUINA.
#
# El alcance es LOCAL. Las transformaciones trabajan sobre bloques basicos,
# que son los tramos sin saltos ni etiquetas en medio. Al cruzar una etiqueta
# o un salto se abre otro bloque y lo que se sabia de cada nombre deja de ser
# seguro, porque el flujo pudo llegar por otro camino. En un programa con
# MIENTRAS esto no es un detalle: la etiqueta de entrada del bucle borra las
# constantes, y por eso la condicion no se pliega aunque antes del bucle la
# variable tuviera un valor conocido.
#
# TECNICAS OBLIGATORIAS DEL ENUNCIADO
#
#   A  Plegado de constantes          O2
#   B  Propagacion de constantes      O1
#   C  Simplificacion algebraica      O3
#   D  Eliminacion de codigo muerto   O7
#   E  Eliminacion de codigo inalcanzable   O5
#
# La tecnica D alcanza tanto a los temporales como a las variables del
# programa. Despues de plegar, una variable del programa puede quedarse sin
# una sola lectura en todo el archivo, y entonces su asignacion ya no puede
# influir en nada de lo que el programa imprime.
#
# TECNICAS ADICIONALES
#
#   O4  Simplificacion del salto con condicion constante
#   O6  Propagacion de copias, que es la que deja temporales sin lector
#   O8  Eliminacion de almacenamiento muerto dentro del bloque
#   O9  Eliminacion de saltos redundantes y etiquetas sin uso
#
# CONDICION QUE SE DEBE CUMPLIR
# El codigo optimizado tiene que comportarse igual que el de partida, solo
# que mas corto o mas rapido. En este archivo esa condicion no se deja a la
# confianza, la etapa 6 la comprueba comparando lo que imprime cada version.


class OptimizadorTAC:
    """Optimiza la representacion intermedia, que aqui son cuadruplas."""

    def __init__(self, cuadruplas):
        # Copia independiente, el codigo original no se toca
        self.codigo_original = list(cuadruplas)
        self.codigo_optimizado = []

        # Tabla de constantes conocidas dentro del bloque basico actual
        self.constantes = {}

        # Cuenta cuantas veces se aplico cada tecnica
        self.aplicadas = {f'O{n}': 0 for n in range(1, 10)}

    # PRIMERO IDENTIFICA VARIABLES TEMPORALES

    def es_temporal(self, nombre):
        """Identifica temporales generados como t1, t2, t3..."""
        return bool(re.fullmatch(r't\d+', str(nombre)))

    # SEGUNDO IDENTIFICA CONSTANTES

    def obtener_constante(self, valor):
        """Devuelve si la direccion es un literal y, de serlo, su valor."""
        return leer_literal(valor)

    def formatear_constante(self, valor):
        """Vuelve a poner el valor en la forma que usan las cuadruplas."""
        if isinstance(valor, bool):
            return 'verdadero' if valor else 'falso'
        if isinstance(valor, str):
            return f'"{valor}"'
        return str(valor)

    # TERCERO PROPAGACION DE CONSTANTES

    def resolver_operando(self, operando):
        """O1. Si el operando es una variable con valor conocido dentro del
        bloque, se sustituye por su constante."""
        if operando in self.constantes:
            self.aplicadas['O1'] += 1
            return self.formatear_constante(self.constantes[operando])
        return operando

    # CUARTO PLEGADO DE CONSTANTES

    def evaluar_operacion(self, operador, izquierda, derecha):
        """O2. Calcula ahora lo que no hace falta calcular al ejecutar."""
        try:
            if operador in ARITMETICOS:
                # Un logico no participa en aritmetica
                if isinstance(izquierda, bool) or isinstance(derecha, bool):
                    return False, None

                # Concatenacion de texto, que tambien se puede plegar
                if isinstance(izquierda, str) or isinstance(derecha, str):
                    if operador == '+' and isinstance(izquierda, str) \
                            and isinstance(derecha, str):
                        return True, izquierda + derecha
                    return False, None

                return True, calcular(operador, izquierda, derecha)

            if operador in RELACIONALES:
                return True, RELACIONALES[operador](izquierda, derecha)

        except (ZeroDivisionError, TypeError, OverflowError):
            # No se pliega si la operacion no es segura
            return False, None

        return False, None

    # QUINTO SIMPLIFICACION ALGEBRAICA

    def simplificar_operacion(self, operador, izquierda, derecha):
        """O3. Identidades que dejan la operacion en un solo operando.

        Solo valen entre numeros. El analisis semantico ya impide mezclar
        texto con aritmetica, asi que un '0' o un '1' en estas posiciones
        solo puede ser el numero.
        """

        # x + 0 = x
        if operador == '+' and derecha in ('0', '0.0'):
            return izquierda
        if operador == '+' and izquierda in ('0', '0.0'):
            return derecha

        # x - 0 = x
        if operador == '-' and derecha in ('0', '0.0'):
            return izquierda

        # x * 1 = x
        if operador == '*' and derecha in ('1', '1.0'):
            return izquierda
        if operador == '*' and izquierda in ('1', '1.0'):
            return derecha

        # x * 0 = 0
        if operador == '*' and (derecha in ('0', '0.0')
                                or izquierda in ('0', '0.0')):
            return '0'

        # x / 1 = x. Es la unica que puede cambiar entero por decimal, porque
        # la division del lenguaje siempre devuelve decimal. El valor numerico
        # no cambia y formatear() los muestra igual.
        # LIMITE CONOCIDO. Un entero de mas de 2**53 si cambia, porque un
        # decimal no puede guardar todas sus cifras.
        if operador == '/' and derecha in ('1', '1.0'):
            return izquierda

        return None

    # SEXTO APLICAR PROPAGACION, PLEGADO Y SIMPLIFICACION

    def propagar_constantes(self, codigo):
        """Primera pasada. Recorre las cuadruplas bloque por bloque."""

        self.constantes = {}
        resultado = []

        for c in codigo:

            # Un bloque basico empieza en una etiqueta. Se olvida lo que se
            # sabia para no propagar entre caminos distintos.
            if c.op == 'label':
                self.constantes.clear()
                resultado.append(c)
                continue

            # La condicion se resuelve antes de decidir el salto
            if c.op == 'ifFalse':
                condicion = self.resolver_operando(c.arg1)
                self.constantes.clear()

                # O4. Una condicion ya resuelta deja de ser bifurcacion.
                # ifFalse salta cuando la condicion no se cumple, asi que con
                # la condicion en falso pasa a ser un salto incondicional y
                # con la condicion en verdadero desaparece.
                if condicion == 'falso':
                    self.aplicadas['O4'] += 1
                    resultado.append(Cuarteto('goto', None, None, c.resultado))
                elif condicion == 'verdadero':
                    self.aplicadas['O4'] += 1
                else:
                    resultado.append(
                        Cuarteto('ifFalse', condicion, None, c.resultado))
                continue

            if c.op == 'goto':
                self.constantes.clear()
                resultado.append(c)
                continue

            # IMPRIMIR. Tiene efecto observable, nunca se quita, pero su
            # argumento si se puede resolver.
            if c.op == 'print':
                resultado.append(
                    Cuarteto('print', self.resolver_operando(c.arg1)))
                continue

            # INSTRUCCIONES ARITMETICAS Y RELACIONALES

            if c.op in ARITMETICOS or c.op in RELACIONALES:
                izquierda = self.resolver_operando(c.arg1)
                derecha = self.resolver_operando(c.arg2)

                es_izq, valor_izq = self.obtener_constante(izquierda)
                es_der, valor_der = self.obtener_constante(derecha)

                # O2. Plegado, por ejemplo t1 = 15 + 14 pasa a t1 = 29
                if es_izq and es_der:
                    valido, valor = self.evaluar_operacion(
                        c.op, valor_izq, valor_der)

                    if valido:
                        self.aplicadas['O2'] += 1
                        self.constantes[c.resultado] = valor
                        # Un temporal plegado desaparece, nadie mas lo mira.
                        # Una variable del programa conserva su asignacion.
                        if not self.es_temporal(c.resultado):
                            resultado.append(
                                Cuarteto('=', self.formatear_constante(valor),
                                         None, c.resultado))
                        continue

                # O3. Simplificacion, por ejemplo t2 = nota + 0 pasa a
                # t2 = nota
                simplificado = self.simplificar_operacion(
                    c.op, izquierda, derecha)

                if simplificado is not None:
                    self.aplicadas['O3'] += 1
                    resultado.append(
                        Cuarteto('=', simplificado, None, c.resultado))

                    es_constante, valor = self.obtener_constante(simplificado)
                    if es_constante:
                        self.constantes[c.resultado] = valor
                    else:
                        self.constantes.pop(c.resultado, None)
                    continue

                # Si no se puede optimizar, se conserva la instruccion
                self.constantes.pop(c.resultado, None)
                resultado.append(
                    Cuarteto(c.op, izquierda, derecha, c.resultado))
                continue

            # INSTRUCCIONES DE ASIGNACION

            if c.op == '=':
                valor_direccion = self.resolver_operando(c.arg1)
                resultado.append(
                    Cuarteto('=', valor_direccion, None, c.resultado))

                es_constante, constante = self.obtener_constante(
                    valor_direccion)
                if es_constante:
                    self.constantes[c.resultado] = constante
                else:
                    self.constantes.pop(c.resultado, None)
                continue

            if c.resultado is not None:
                self.constantes.pop(c.resultado, None)
            resultado.append(c)

        return resultado

    # SEPTIMO PROPAGACION DE COPIAS

    def propagar_copias(self, codigo):
        """O6. Una copia t = x deja que los usos posteriores de t lean
        directamente x. Por si sola no borra nada, pero deja temporales sin
        lector, que es lo que la eliminacion de codigo muerto va a quitar.
        """

        copias = {}
        salida = []

        for c in codigo:

            if c.op == 'ifFalse':
                condicion = copias.get(c.arg1, c.arg1)
                if condicion != c.arg1:
                    self.aplicadas['O6'] += 1
                salida.append(
                    Cuarteto('ifFalse', condicion, None, c.resultado))
                copias.clear()
                continue

            if c.op in ('label', 'goto'):
                copias.clear()
                salida.append(c)
                continue

            if c.op == 'print':
                argumento = copias.get(c.arg1, c.arg1)
                if argumento != c.arg1:
                    self.aplicadas['O6'] += 1
                salida.append(Cuarteto('print', argumento))
                continue

            a1 = copias.get(c.arg1, c.arg1)
            a2 = copias.get(c.arg2, c.arg2)
            if a1 != c.arg1 or a2 != c.arg2:
                self.aplicadas['O6'] += 1

            # Escribir en un nombre invalida lo que se sabia de el y tambien
            # toda copia que lo tenia como origen.
            copias.pop(c.resultado, None)
            for destino in [k for k, v in copias.items()
                            if v == c.resultado]:
                copias.pop(destino)

            if c.op == '=' and a1 is not None \
                    and not self.obtener_constante(a1)[0]:
                copias[c.resultado] = a1

            salida.append(Cuarteto(c.op, a1, a2, c.resultado))

        return salida

    # OCTAVO ELIMINACION DE CODIGO INALCANZABLE

    def eliminar_codigo_inalcanzable(self, codigo):
        """O5. Recorre el grafo de flujo desde la primera instruccion y
        descarta todo lo que ningun camino visita."""

        etiquetas = {c.resultado: i
                     for i, c in enumerate(codigo) if c.op == 'label'}
        alcanzables = set()
        pendientes = [0] if codigo else []

        while pendientes:
            indice = pendientes.pop()
            if indice < 0 or indice >= len(codigo) or indice in alcanzables:
                continue
            alcanzables.add(indice)

            c = codigo[indice]
            # Salto incondicional, solo se visita su destino
            if c.op == 'goto':
                if c.resultado in etiquetas:
                    pendientes.append(etiquetas[c.resultado])
            # Salto condicional, se visitan los dos caminos
            elif c.op == 'ifFalse':
                if c.resultado in etiquetas:
                    pendientes.append(etiquetas[c.resultado])
                pendientes.append(indice + 1)
            else:
                pendientes.append(indice + 1)

        self.aplicadas['O5'] += len(codigo) - len(alcanzables)
        return [c for i, c in enumerate(codigo) if i in alcanzables]

    # NOVENO ELIMINACION DE CODIGO MUERTO

    def eliminar_codigo_muerto(self, codigo):
        """O7. Quita la instruccion que escribe en un nombre que nadie lee en
        todo el programa, sea un temporal o una variable del programa.

            t1 = a + b
            t2 = t1 * 2      <- nadie lee t2, sobra
            t3 = t1 - 5

        Despues de propagar y plegar, una variable del programa puede quedar
        en la misma situacion. En el programa del enunciado el promedio se
        calcula en compilacion, asi que las notas que lo alimentaban dejan de
        leerse y sus asignaciones tampoco sirven ya para nada.

            nota1 = 15       <- ya nadie lee nota1
            promedio = 15.5  <- ya nadie lee promedio
            print "APROBADO"

        El criterio es el mas conservador posible, cero lecturas en el
        programa entero. Al no quedar ninguna lectura, da igual por que camino
        pase el flujo ni cuantas vueltas de el bucle, no hay forma de que esa
        escritura influya en lo que el programa imprime. Por eso no hace falta
        analisis de vivacidad y el resultado es valido tambien dentro de un
        MIENTRAS.

        Se repite hasta que no haya cambios, porque quitar una instruccion
        puede dejar sin lector a la que la alimentaba.
        """

        codigo = list(codigo)
        cambio = True

        while cambio:
            cambio = False

            # Contabilizar las lecturas de cada nombre
            usos = {}
            for c in codigo:
                operandos = []
                if c.op in ARITMETICOS or c.op in RELACIONALES:
                    operandos = [c.arg1, c.arg2]
                elif c.op in ('=', 'ifFalse', 'print'):
                    operandos = [c.arg1]

                for operando in operandos:
                    if operando is None:
                        continue
                    usos[operando] = usos.get(operando, 0) + 1

            nuevo_codigo = []
            for c in codigo:
                # La division se conserva aunque nadie la lea, porque podria
                # producir una division entre cero. El print tampoco se
                # quita nunca, porque su efecto es la salida del programa, y
                # label, goto e ifFalse no escriben en ningun nombre.
                escribe = (c.op == '='
                           or (c.op in ARITMETICOS and c.op != '/')
                           or c.op in RELACIONALES)
                sin_uso = usos.get(c.resultado, 0) == 0

                if escribe and sin_uso:
                    cambio = True
                    self.aplicadas['O7'] += 1
                    continue

                nuevo_codigo.append(c)

            codigo = nuevo_codigo

        return codigo

    # DECIMO ALMACENAMIENTO MUERTO

    def eliminar_almacenamiento_muerto(self, codigo):
        """O8. Una variable que se vuelve a escribir sin que nadie haya leido
        lo anterior. La primera escritura no sirve para nada.

            total = precio * 1.15
            total = precio + impuesto    <- la de arriba se pierde

        Solo dentro del bloque basico. Al cruzar una etiqueta o un salto se
        olvida lo pendiente, porque esa escritura si podria leerse por otro
        camino, que es justo lo que pasa con un bucle.
        """

        pendientes = {}
        a_quitar = set()

        for i, c in enumerate(codigo):

            if c.op in ('label', 'goto', 'ifFalse'):
                pendientes.clear()
                continue

            # Primero las lecturas, que salvan la escritura anterior
            for operando in (c.arg1, c.arg2):
                pendientes.pop(operando, None)

            if c.op == 'print':
                continue

            # Solo se descarta una escritura que no puede fallar ni tiene
            # efecto propio. La division queda fuera.
            segura = (c.op == '='
                      or (c.op in ARITMETICOS and c.op != '/')
                      or c.op in RELACIONALES)

            if not segura:
                pendientes.pop(c.resultado, None)
                continue

            if c.resultado in pendientes:
                a_quitar.add(pendientes[c.resultado])
                self.aplicadas['O8'] += 1

            pendientes[c.resultado] = i

        return [c for i, c in enumerate(codigo) if i not in a_quitar]

    # DECIMO PRIMERO LIMPIEZA DE SALTOS Y ETIQUETAS

    def limpiar_saltos(self, codigo):
        """O9. Un goto a la instruccion siguiente no hace nada, y una
        etiqueta a la que ya nadie salta solo ocupa lugar."""

        salida = []
        for i, c in enumerate(codigo):
            siguiente = codigo[i + 1] if i + 1 < len(codigo) else None
            if (c.op == 'goto' and siguiente is not None
                    and siguiente.op == 'label'
                    and siguiente.resultado == c.resultado):
                self.aplicadas['O9'] += 1
                continue
            salida.append(c)

        usadas = {c.resultado for c in salida
                  if c.op in ('goto', 'ifFalse')}
        limpio = [c for c in salida
                  if c.op != 'label' or c.resultado in usadas]
        self.aplicadas['O9'] += len(salida) - len(limpio)
        return limpio

    # DECIMO SEGUNDO EL RECORRIDO COMPLETO

    def optimizar(self, mostrar_fases=False):
        """Aplica las tecnicas en orden. Cada una habilita a la siguiente."""

        fases = [
            ("Propagacion y plegado de constantes, simplificacion algebraica",
             self.propagar_constantes),
            ("Propagacion de copias", self.propagar_copias),
            ("Eliminacion de codigo inalcanzable",
             self.eliminar_codigo_inalcanzable),
            ("Eliminacion de codigo muerto", self.eliminar_codigo_muerto),
            ("Eliminacion de almacenamiento muerto",
             self.eliminar_almacenamiento_muerto),
            ("Eliminacion de saltos y etiquetas sin uso", self.limpiar_saltos),
        ]

        codigo = self.codigo_original
        for nombre, fase in fases:
            antes = len(codigo)
            codigo = fase(codigo)
            if mostrar_fases:
                print(f"   [OK] {nombre:<62}{antes:>3} -> {len(codigo):>3}")

        self.codigo_optimizado = codigo
        return codigo

    def informe(self):
        """Que tecnicas se aplicaron y cuantas veces."""
        nombres = {
            'O1': 'propagacion de constantes',
            'O2': 'plegado de constantes',
            'O3': 'simplificacion algebraica',
            'O4': 'simplificacion del salto condicional',
            'O5': 'eliminacion de codigo inalcanzable',
            'O6': 'propagacion de copias',
            'O7': 'eliminacion de codigo muerto',
            'O8': 'almacenamiento muerto dentro del bloque',
            'O9': 'eliminacion de saltos y etiquetas sin uso',
        }
        print("\nTECNICAS DE OPTIMIZACION APLICADAS")
        for codigo, nombre in nombres.items():
            veces = self.aplicadas[codigo]
            marca = f"{veces} vez" if veces == 1 else f"{veces} veces"
            print(f"   {codigo}  {nombre:<44}{marca}")


# ---------------------------------------------------------------------------
# PARTE 6 - MAQUINA DE CUADRUPLAS
# ---------------------------------------------------------------------------
# Ejecuta las cuadruplas directamente, con un contador de programa y una
# tabla de etiquetas. Sirve para comprobar que la version original y la
# optimizada producen la misma salida observable, que es lo que pide la
# etapa de comparacion.

LIMITE_DE_VUELTAS = 100000


def formatear(valor):
    if isinstance(valor, bool):
        return 'verdadero' if valor else 'falso'
    if isinstance(valor, float) and valor == int(valor):
        return str(int(valor))
    return str(valor)


def resolver(direccion, memoria):
    """Convierte una direccion de cuadrupla en su valor."""
    if direccion is None:
        return None
    es_literal, valor = leer_literal(direccion)
    if es_literal:
        return valor
    texto = str(direccion)
    if texto in memoria:
        return memoria[texto]
    raise NameError(f"la direccion '{texto}' no tiene valor")


def ejecutar_cuadruplas(cuadruplas):
    """Devuelve la lista de lo que imprimio el programa y su memoria final."""

    etiquetas = {c.resultado: i
                 for i, c in enumerate(cuadruplas) if c.op == 'label'}
    memoria = {}
    salida = []
    pc = 0
    vueltas = 0

    while pc < len(cuadruplas):
        c = cuadruplas[pc]
        op = c.op

        if op == 'label':
            pc += 1
            continue

        if op == 'goto':
            destino = etiquetas[c.resultado]
            # Un salto hacia atras es una vuelta de MIENTRAS. Se cuentan
            # vueltas y no instrucciones para que el limite sea el mismo que
            # el del interprete del arbol.
            if destino <= pc:
                vueltas += 1
                if vueltas > LIMITE_DE_VUELTAS:
                    raise RuntimeError("el codigo intermedio no termina")
            pc = destino
            continue

        if op == 'ifFalse':
            if not resolver(c.arg1, memoria):
                pc = etiquetas[c.resultado]
                continue
            pc += 1
            continue

        if op == 'print':
            salida.append(formatear(resolver(c.arg1, memoria)))

        elif op == '=':
            memoria[c.resultado] = resolver(c.arg1, memoria)

        elif op in ARITMETICOS:
            a = resolver(c.arg1, memoria)
            b = resolver(c.arg2, memoria)
            memoria[c.resultado] = calcular(op, a, b)

        elif op in RELACIONALES:
            memoria[c.resultado] = RELACIONALES[op](
                resolver(c.arg1, memoria), resolver(c.arg2, memoria))

        pc += 1

    return salida, memoria


# ---------------------------------------------------------------------------
# PARTE 7 - COMPARACION DE LA REPRESENTACION INTERMEDIA   (etapa 4)
# ---------------------------------------------------------------------------
# Compara la representacion original con la optimizada en cantidad de
# cuadruplas, instrucciones eliminadas, operaciones simplificadas y
# porcentaje de reduccion, y comprueba que las dos produzcan la misma
# salida observable.
#
#   Porcentaje = ((originales - optimizadas) / originales) x 100

def comparar_representaciones(originales, optimizadas, optimizador):
    print("\nCOMPARACION DE LA REPRESENTACION INTERMEDIA")

    cantidad_original = len(originales)
    cantidad_optimizada = len(optimizadas)
    eliminadas = cantidad_original - cantidad_optimizada

    # Las operaciones simplificadas son las que cambiaron de forma sin
    # desaparecer, que es lo que hacen el plegado y las identidades.
    simplificadas = (optimizador.aplicadas['O2']
                     + optimizador.aplicadas['O3']
                     + optimizador.aplicadas['O4'])

    if cantidad_original:
        porcentaje = (eliminadas / cantidad_original) * 100
    else:
        porcentaje = 0.0

    filas = [
        ("Cuadruplas originales", cantidad_original),
        ("Cuadruplas optimizadas", cantidad_optimizada),
        ("Instrucciones eliminadas", eliminadas),
        ("Operaciones simplificadas", simplificadas),
        ("Porcentaje de reduccion", f"{porcentaje:.2f} %"),
    ]
    for etiqueta, valor in filas:
        print(f"   {etiqueta:<30}{valor}")

    # Verificacion de que las dos versiones se comportan igual
    try:
        salida_original, _ = ejecutar_cuadruplas(originales)
        salida_optimizada, _ = ejecutar_cuadruplas(optimizadas)
        iguales = salida_original == salida_optimizada
        print(f"   {'Salida del original':<30}{salida_original}")
        print(f"   {'Salida del optimizado':<30}{salida_optimizada}")
        print(f"   {'Mismo resultado observable':<30}"
              f"{'si' if iguales else 'NO'}")
    except (NameError, ArithmeticError, RuntimeError) as fallo:
        print(f"   No se pudo comparar la ejecucion, {fallo}")
        return None

    return porcentaje


# ---------------------------------------------------------------------------
# PARTE 8 - GENERACION DE PYTHON BYTECODE   (etapa 5)
# ---------------------------------------------------------------------------
# RESTRICCION FUNDAMENTAL DEL ENUNCIADO
# Este generador NO recibe el AST ni las cuadruplas originales. Su unica
# entrada es la lista de cuadruplas OPTIMIZADAS. Por eso no puede apoyarse
# en la estructura del programa fuente y tiene que reconstruir el control
# de flujo a partir de las etiquetas y los saltos.
#
# COMO SE RECONSTRUYE EL FLUJO
# Las cuadruplas se parten en BLOQUES BASICOS. Un bloque empieza en la
# primera instruccion, en cada etiqueta y despues de cada salto. Cada bloque
# se vuelve una rama de un despachador, y el salto se traduce en cambiar el
# nombre del bloque siguiente.
#
#       _bloque = 'L1'
#       while _bloque is not None:
#           if _bloque == 'L1':
#               t1 = (continuar == 1)
#               _bloque = 'L2' if t1 else 'L3'
#
# Cuando el codigo optimizado no tiene ningun salto, lo que ocurre con los
# programas sin SI ni MIENTRAS, se emite Python secuencial sin despachador.
#
# DE TRES DIRECCIONES A PILA
# El cambio de fondo no esta en el arbol sino en la maquina que recibe el
# resultado. Las tres direcciones nombran temporales, t1 = a + b. La maquina
# virtual de Python trabaja con una pila, LOAD_NAME a, LOAD_NAME b,
# BINARY_OP +, STORE_NAME t1. Por eso en el bytecode los temporales dejan de
# aparecer como registros, la pila cumple su papel.

import dis
import sys


class GeneradorPythonBytecode:
    """Traduce las cuadruplas optimizadas a codigo fuente Python y lo
    compila con compile() para obtener el objeto de codigo."""

    def __init__(self, cuadruplas_optimizadas):
        self.cuadruplas = list(cuadruplas_optimizadas)
        self.codigo_python = ''

    # TRADUCCION DE UNA DIRECCION

    def traducir_operando(self, direccion):
        """Una direccion de cuadrupla es un literal o un nombre."""
        if direccion is None:
            return 'None'
        es_literal, valor = leer_literal(direccion)
        return repr(valor) if es_literal else str(direccion)

    # TRADUCCION DE UNA INSTRUCCION SIN SALTO

    def traducir_instruccion(self, c):
        a1 = self.traducir_operando(c.arg1)

        if c.op == '=':
            return f"{c.resultado} = {a1}"

        if c.op in ARITMETICOS or c.op in RELACIONALES:
            a2 = self.traducir_operando(c.arg2)
            return f"{c.resultado} = ({a1} {c.op} {a2})"

        if c.op == 'print':
            return f"print({a1})"

        raise TypeError(f"no hay traduccion a Python para la cuadrupla "
                        f"'{c.op}'")

    # PARTICION EN BLOQUES BASICOS

    def partir_en_bloques(self):
        """Devuelve la lista de bloques, cada uno con su nombre, sus
        instrucciones y a donde sigue."""

        codigo = self.cuadruplas
        if not codigo:
            return []

        # Una instruccion inicia bloque si es la primera, si es una etiqueta
        # o si viene justo despues de un salto.
        inicios = {0}
        for i, c in enumerate(codigo):
            if c.op == 'label':
                inicios.add(i)
            if c.op == 'goto' and i + 1 < len(codigo):
                inicios.add(i + 1)
            # Un ifFalse tiene dos salidas, la etiqueta a la que salta y la
            # instruccion siguiente, que es la rama verdadera. Esa siguiente
            # abre bloque aunque no lleve etiqueta propia.
            if c.op == 'ifFalse' and i + 1 < len(codigo):
                inicios.add(i + 1)

        ordenados = sorted(inicios)
        nombre_de = {}
        for n, i in enumerate(ordenados):
            c = codigo[i]
            nombre_de[i] = c.resultado if c.op == 'label' else f"B{n}"

        bloques = []
        for posicion, inicio in enumerate(ordenados):
            fin = (ordenados[posicion + 1] if posicion + 1 < len(ordenados)
                   else len(codigo))
            siguiente = nombre_de.get(ordenados[posicion + 1]) \
                if posicion + 1 < len(ordenados) else None

            instrucciones = []
            salto = None
            i = inicio
            while i < fin:
                c = codigo[i]

                if c.op == 'label':
                    i += 1
                    continue

                if c.op == 'goto':
                    salto = ('goto', c.resultado)
                    i += 1
                    continue

                if c.op == 'ifFalse':
                    # ifFalse salta cuando la condicion no se cumple, asi que
                    # la rama verdadera es la instruccion siguiente y la falsa
                    # es la etiqueta del salto.
                    salto = ('si', self.traducir_operando(c.arg1),
                             siguiente, c.resultado)
                    i += 1
                    continue

                instrucciones.append(self.traducir_instruccion(c))
                i += 1

            bloques.append({'nombre': nombre_de[inicio],
                            'instrucciones': instrucciones,
                            'salto': salto,
                            'siguiente': siguiente})
        return bloques

    # GENERACION DEL CODIGO FUENTE PYTHON

    def generar_codigo_fuente(self):
        hay_saltos = any(c.op in ('label', 'goto', 'ifFalse')
                         for c in self.cuadruplas)

        if not hay_saltos:
            # Sin saltos el programa es una secuencia, no hace falta
            # despachador.
            lineas = [self.traducir_instruccion(c) for c in self.cuadruplas]
            self.codigo_python = "\n".join(lineas) + "\n" if lineas else "pass\n"
            return self.codigo_python

        bloques = self.partir_en_bloques()
        lineas = [f"_bloque = {bloques[0]['nombre']!r}",
                  "while _bloque is not None:"]

        for posicion, bloque in enumerate(bloques):
            guardia = 'if' if posicion == 0 else 'elif'
            lineas.append(f"    {guardia} _bloque == {bloque['nombre']!r}:")

            for instruccion in bloque['instrucciones']:
                lineas.append(f"        {instruccion}")

            salto = bloque['salto']
            if salto is None:
                destino = bloque['siguiente']
                lineas.append(f"        _bloque = {destino!r}")
            elif salto[0] == 'goto':
                lineas.append(f"        _bloque = {salto[1]!r}")
            else:
                _, condicion, verdadero, falso = salto
                lineas.append(f"        _bloque = {verdadero!r} "
                              f"if {condicion} else {falso!r}")

        self.codigo_python = "\n".join(lineas) + "\n"
        return self.codigo_python

    def generar_objeto_codigo(self):
        """mode exec permite compilar un programa con varias sentencias."""
        if not self.codigo_python:
            self.generar_codigo_fuente()
        return compile(self.codigo_python,
                       filename="<generado_desde_cuadruplas_optimizadas>",
                       mode="exec")


def mostrar_codigo_python(codigo_python):
    print("\nCODIGO PYTHON GENERADO DESDE LAS CUADRUPLAS OPTIMIZADAS")
    for numero, linea in enumerate(codigo_python.rstrip().split('\n'), 1):
        print(f"{numero:02d}. {linea}")


def imprimir_bytecode(objeto_codigo):
    """Desensamblado con la herramienta oficial de Python."""
    print("\nPYTHON BYTECODE, DESENSAMBLADO")
    print("   las instrucciones varian segun la version de Python, esta es "
          f"la {'.'.join(str(n) for n in sys.version_info[:3])}")
    dis.dis(objeto_codigo)


def imprimir_instrucciones_bytecode(objeto_codigo):
    """Las mismas instrucciones como registros, para poder contarlas y
    compararlas con las cuadruplas."""
    print("\nINSTRUCCIONES DE BYTECODE")
    print(f"   {'OFFSET':<9}{'OPCODE':<26}{'ARGUMENTO':<12}{'DETALLE'}")
    for instruccion in dis.get_instructions(objeto_codigo):
        argumento = '-' if instruccion.arg is None else str(instruccion.arg)
        detalle = instruccion.argrepr if instruccion.argrepr else '-'
        print(f"   {instruccion.offset:<9}{instruccion.opname:<26}"
              f"{argumento:<12}{detalle}")


def ejecutar_bytecode(objeto_codigo, mostrar=True):
    """Ejecuta el objeto de codigo en un espacio de nombres propio, para no
    tocar la memoria que usan las otras dos ejecuciones. Devuelve lo que
    imprimio y las variables que quedaron."""

    # El bytecode se ejecuta con un print propio que da a los valores la
    # misma forma que el interprete del arbol y la maquina de cuadruplas.
    # Sin esto, una division exacta saldria aqui como 5.0 y en los otros dos
    # caminos como 5, y la comparacion marcaria una diferencia que no existe.
    recogidas = []

    def print_del_compilador(valor):
        recogidas.append(formatear(valor))

    entorno = {'__builtins__': {'print': print_del_compilador}}
    exec(objeto_codigo, entorno)

    salida = recogidas
    resultados = {nombre: valor for nombre, valor in entorno.items()
                  if not nombre.startswith('__') and nombre != '_bloque'}

    if mostrar:
        print("\n   salida del bytecode      ", salida)
        print("   memoria tras ejecutarlo  ",
              {k: formatear(v) for k, v in resultados.items()
               if not es_temporal(k)})

    return salida, resultados


# ---------------------------------------------------------------------------
# PARTE 9 - INTERPRETE DEL ARBOL
# ---------------------------------------------------------------------------
# Ejecuta el AST directamente. No forma parte de las etapas pedidas, es la
# referencia contra la que se contrastan las otras dos ejecuciones. Si el
# arbol, las cuadruplas optimizadas y el bytecode no dan la misma salida,
# alguna de las traducciones esta mal.

variables = {}


def eval_expr(node):

    if isinstance(node, Number):
        return node.value

    if isinstance(node, String):
        return node.value

    if isinstance(node, Variable):
        if node.name not in variables:
            raise NameError(f"la variable '{node.name}' no esta definida")
        return variables[node.name]

    if isinstance(node, UnaryOp):
        return -eval_expr(node.operand)

    if isinstance(node, BinOp):
        izquierda = eval_expr(node.left)
        derecha = eval_expr(node.right)
        # Segunda barrera. El analisis semantico solo ve el cero literal,
        # calcular() cubre el divisor que sale de una operacion.
        return calcular(node.op, izquierda, derecha)

    if isinstance(node, Compare):
        return RELACIONALES[node.op](eval_expr(node.left),
                                     eval_expr(node.right))

    raise TypeError("nodo no reconocido en la expresion")


def ejecutar_arbol(ast):
    """Devuelve la lista de lo que imprimio el programa."""
    variables.clear()
    salida = []
    _ejecutar_bloque(ast, salida, [0])
    return salida


def _ejecutar_bloque(instrucciones, salida, vueltas):
    for node in instrucciones:

        if isinstance(node, Assign):
            variables[node.var.name] = eval_expr(node.expr)

        elif isinstance(node, PrintStatement):
            salida.append(formatear(eval_expr(node.expr)))

        elif isinstance(node, IfStatement):
            if eval_expr(node.condition):
                _ejecutar_bloque(node.if_body, salida, vueltas)
            elif node.else_body:
                _ejecutar_bloque(node.else_body, salida, vueltas)

        elif isinstance(node, WhileStatement):
            while eval_expr(node.condition):
                vueltas[0] += 1
                if vueltas[0] > LIMITE_DE_VUELTAS:
                    raise RuntimeError("el MIENTRAS no termina")
                _ejecutar_bloque(node.body, salida, vueltas)


# ---------------------------------------------------------------------------
# PARTE 10 - PRUEBAS OBLIGATORIAS
# ---------------------------------------------------------------------------

def procesar(codigo, titulo, detallado=False):
    """Recorre las cinco etapas sobre un programa fuente."""

    print()
    print("-" * 70)
    print(titulo)
    print("-" * 70)
    # Se quitan los saltos de linea sobrantes de los extremos para que la
    # linea 1 sea el INICIO. Si no, el salto con el que abre la cadena del
    # archivo correria en uno todos los numeros que reportan los errores.
    codigo = codigo.strip('\n')
    print(codigo)

    global hubo_error
    hubo_error = False
    lexer.lineno = 1

    ast = parser.parse(codigo, lexer=lexer)
    if ast is None or hubo_error:
        print("\nEl programa no se analizo por un error de sintaxis.")
        return

    # ETAPA 1. ANALISIS SEMANTICO
    analizar_semantica(ast)

    if detallado:
        print("\nARBOL DE SINTAXIS ABSTRACTA")
        print_ast(ast)

    if advertencias:
        print("\nADVERTENCIAS SEMANTICAS")
        for a in advertencias:
            print("   " + a)

    if errores:
        print("\nERRORES SEMANTICOS")
        for e in errores:
            print("   " + e)
        print("\nNo se genero representacion intermedia, el analisis "
              "semantico encontro errores.")
        return

    mostrar_tabla_simbolos()

    # ETAPA 2. REPRESENTACION INTERMEDIA
    generador = GeneradorTAC()
    cuadruplas = generador.generar_programa(ast)
    imprimir_tac(cuadruplas)
    if detallado:
        imprimir_cuadruplas(cuadruplas)

    # ETAPA 3. OPTIMIZACION
    print("\nPROCESO DE OPTIMIZACION")
    optimizador = OptimizadorTAC(cuadruplas)
    optimizadas = optimizador.optimizar(mostrar_fases=True)
    imprimir_tac(optimizadas, "CUADRUPLAS OPTIMIZADAS")
    if detallado:
        imprimir_cuadruplas(optimizadas, "CUADRUPLAS OPTIMIZADAS, EN TABLA")
    optimizador.informe()

    # ETAPA 4. COMPARACION
    comparar_representaciones(cuadruplas, optimizadas, optimizador)

    # ETAPA 5. PYTHON BYTECODE, SOLO DESDE LAS CUADRUPLAS OPTIMIZADAS
    try:
        bytecode = GeneradorPythonBytecode(optimizadas)
        codigo_python = bytecode.generar_codigo_fuente()
        objeto_codigo = bytecode.generar_objeto_codigo()
    except (TypeError, SyntaxError) as fallo:
        print(f"\nNo se pudo generar el bytecode, {fallo}")
        return

    mostrar_codigo_python(codigo_python)
    if detallado:
        imprimir_bytecode(objeto_codigo)
        imprimir_instrucciones_bytecode(objeto_codigo)

    # LAS TRES EJECUCIONES DEBEN COINCIDIR
    try:
        por_arbol = ejecutar_arbol(ast)
        por_cuadruplas, _ = ejecutar_cuadruplas(optimizadas)
        por_bytecode, _ = ejecutar_bytecode(objeto_codigo, mostrar=False)

        print("\nCOMPROBACION FINAL")
        print(f"   {'interprete del arbol':<28}{por_arbol}")
        print(f"   {'cuadruplas optimizadas':<28}{por_cuadruplas}")
        print(f"   {'python bytecode':<28}{por_bytecode}")
        iguales = por_arbol == por_cuadruplas == por_bytecode
        print(f"   {'coinciden las tres':<28}{'si' if iguales else 'NO'}")
    except (NameError, ArithmeticError, TypeError, RuntimeError) as fallo:
        print(f"\nError de ejecucion, {fallo}")


# PROGRAMA DEL ENUNCIADO

PROGRAMA = """
INICIO
continuar = 1;
MIENTRAS (continuar == 1) {
    nota1 = 15;
    nota2 = 14;
    parcial = 16;
    final = 17;
    promedio = (nota1 + nota2 + parcial + final) / 4;
    SI (promedio >= 11) {
        imprimir("APROBADO");
    }
    SINO {
        imprimir("DESAPROBADO");
    }
    continuar = 0;
}
FIN
"""

# 1. OPERACIONES ARITMETICAS Y ASIGNACIONES

ARITMETICA = """
INICIO
base = 20;
bono = 5;
total = base * 3 + bono - 2;
mitad = total / 2;
imprimir(total);
imprimir(mitad);
FIN
"""

# 2. ESTRUCTURA SI - SINO, con una condicion que no se puede resolver
#    en compilacion porque el valor sale de un bucle

SI_SINO = """
INICIO
intentos = 3;
MIENTRAS (intentos > 0) {
    intentos = intentos - 1;
}
SI (intentos == 0) {
    imprimir("SIN INTENTOS");
}
SINO {
    imprimir("QUEDAN INTENTOS");
}
FIN
"""

# 3. PLEGADO Y PROPAGACION DE CONSTANTES

CONSTANTES = """
INICIO
a = 10;
b = a + 5;
c = b * 2;
d = c - a;
imprimir(d);
FIN
"""

# 4. CODIGO MUERTO Y SIMPLIFICACION ALGEBRAICA
#    'auxiliar' recibe un valor y nunca se lee, y las identidades x + 0,
#    x * 1 y x / 1 dejan la operacion en un solo operando.

CODIGO_MUERTO = """
INICIO
contador = 2;
MIENTRAS (contador > 0) {
    dato = contador * 1;
    ajuste = dato + 0;
    sobra = ajuste * 0;
    resultado = ajuste / 1;
    imprimir(resultado);
    contador = contador - 1;
}
FIN
"""

# 5. ERRORES SEMANTICOS

CON_ERRORES = """
INICIO
mensaje = "hola";
suma = mensaje + 5;
division = 10 / 0;
SI (mensaje > 3) {
    imprimir(desconocida);
}
FIN
"""

# 6. ANIDAMIENTO PROFUNDO
#    Un MIENTRAS dentro de otro MIENTRAS, y dentro un SI - SINO que lleva
#    otro SI - SINO en su rama falsa. Son ocho etiquetas y seis temporales
#    sobre una lista de cuadruplas que es plana, sin ninguna marca de donde
#    empieza o termina cada bloque. El generador de bytecode tiene que
#    reconstruir todo ese control de flujo partiendo en bloques basicos.
#    Aqui no hay nada que optimizar, y ese es el punto: lo que se comprueba
#    es que la traduccion sea correcta, no que acorte.

ANIDAMIENTO = """
INICIO
fila = 3;
MIENTRAS (fila > 0) {
    columna = 2;
    MIENTRAS (columna > 0) {
        SI (fila > columna) {
            imprimir("MAYOR");
        }
        SINO {
            SI (fila == columna) {
                imprimir("IGUAL");
            }
            SINO {
                imprimir("MENOR");
            }
        }
        columna = columna - 1;
    }
    fila = fila - 1;
}
FIN
"""

# 7. LA FRONTERA DEL OPTIMIZADOR
#    Las dos mitades calculan (x * 5 + 10) / 2 con x valiendo 8, y las dos
#    imprimen 25. La primera lo resuelve en compilacion y queda en una sola
#    instruccion. La segunda no, porque el 8 se forma dentro de un bucle y
#    la etiqueta de entrada borra la tabla de constantes.
#
#    La diferencia no esta en la aritmetica, que es identica, sino en el
#    alcance local del optimizador. Sirve para responder por que una
#    expresion se pliega y otra igual no.

FRONTERA = """
INICIO
base = 8;
enCompilacion = (base * 5 + 10) / 2;
imprimir(enCompilacion);
acumulado = 2;
vueltas = 3;
MIENTRAS (vueltas > 0) {
    acumulado = acumulado + 2;
    vueltas = vueltas - 1;
}
enEjecucion = (acumulado * 5 + 10) / 2;
imprimir(enEjecucion);
FIN
"""

# 8. CASCADA DE CODIGO MUERTO
#    'sobra' no se lee, asi que su instruccion se va. Al irse, 'c' se queda
#    sin lector y tambien se va, y con el mismo razonamiento caen 'b' y 'a'.
#    Son cuatro pasos encadenados que una sola pasada no encuentra, de ahi
#    que la eliminacion se repita hasta que no haya cambios.
#
#    'ultimo' se escribe en el mismo sitio y con la misma forma que los
#    anteriores, pero se lee despues del bucle y por eso sobrevive. Eso es
#    lo que separa una eliminacion correcta de una que borra de mas.

CASCADA = """
INICIO
n = 3;
ultimo = 0;
MIENTRAS (n > 0) {
    a = n * 2;
    b = a + 1;
    c = b * 3;
    sobra = c - 4;
    ultimo = n;
    n = n - 1;
}
imprimir(ultimo);
FIN
"""

# 9. DIAGNOSTICOS QUE NO NECESITAN EJECUTAR EL PROGRAMA
#    El bucle no modifica ninguna variable de su condicion, asi que no
#    termina nunca, y eso se sabe sin correrlo (E09). El divisor no es el
#    literal cero sino una variable cuyo valor conocido es cero (E12).
#    Ademas salen las cuatro advertencias del catalogo, que senalan codigo
#    valido pero sospechoso y no detienen la compilacion.

SIN_EJECUTAR = """
INICIO
limite = 10;
contador = 1;
MIENTRAS (contador < limite) {
    imprimir("VUELTA");
}
divisor = 0;
resultado = 100 / divisor;
promedio = 7.5;
SI (promedio == 7.5) {
    imprimir("EXACTO");
}
SI (contador == contador) {
    imprimir("SIEMPRE");
}
SI (3 > 2) {
    imprimir("DECIDIDO");
}
FIN
"""


if __name__ == '__main__':
    procesar(PROGRAMA, "PROGRAMA DEL ENUNCIADO", detallado=True)
    procesar(ARITMETICA, "1. OPERACIONES ARITMETICAS Y ASIGNACIONES")
    procesar(SI_SINO, "2. ESTRUCTURA SI - SINO")
    procesar(CONSTANTES, "3. PLEGADO Y PROPAGACION DE CONSTANTES")
    procesar(CODIGO_MUERTO, "4. CODIGO MUERTO Y SIMPLIFICACION ALGEBRAICA")
    procesar(CON_ERRORES, "5. ERRORES SEMANTICOS")
    procesar(ANIDAMIENTO, "6. ANIDAMIENTO PROFUNDO")
    procesar(FRONTERA, "7. LA FRONTERA DEL OPTIMIZADOR")
    procesar(CASCADA, "8. CASCADA DE CODIGO MUERTO")
    procesar(SIN_EJECUTAR, "9. DIAGNOSTICOS SIN EJECUTAR EL PROGRAMA")
