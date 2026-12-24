import io
import os
import re
import sys
import json
import time
import dis
import socket
import threading
import webbrowser
import contextlib
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


# ---------------------------------------------------------------------------
# CARGA DEL COMPILADOR
# ---------------------------------------------------------------------------

CARPETA = os.path.dirname(os.path.abspath(__file__))


def cargar_compilador():
    """Busca el modulo del compilador en la carpeta de este archivo.
    Primero Compilador_Final.py; si no esta, cualquier .py que defina
    GeneradorTAC y que no sea otra interfaz."""
    if CARPETA not in sys.path:
        sys.path.insert(0, CARPETA)

    candidatos = ['Compilador_Final']
    for nombre in sorted(os.listdir(CARPETA)):
        if nombre.endswith('.py') and nombre != os.path.basename(__file__):
            candidatos.append(nombre[:-3])

    for nombre in dict.fromkeys(candidatos):
        ruta = os.path.join(CARPETA, nombre + '.py')
        if not os.path.exists(ruta):
            continue
        try:
            with open(ruta, encoding='utf-8') as archivo:
                texto = archivo.read()
            if 'class GeneradorTAC' not in texto:
                continue
            if 'BaseHTTPRequestHandler' in texto:
                continue
            spec = importlib.util.spec_from_file_location(nombre, ruta)
            modulo = importlib.util.module_from_spec(spec)
            sys.modules[nombre] = modulo
            with contextlib.redirect_stdout(io.StringIO()):
                spec.loader.exec_module(modulo)
            modulo.__texto_fuente__ = texto
            return modulo
        except Exception:
            continue
    return None


C = cargar_compilador()


def catalogo_de_codigos():
    """Lee el catalogo E01..E12 y A01..A05 de los comentarios del compilador,
    asi la interfaz siempre muestra lo mismo que documenta el codigo."""
    salida = []
    texto = getattr(C, '__texto_fuente__', '')
    for linea in texto.split('\n'):
        m = re.match(r'^#\s+([EA]\d{2})\s+(?:-\s+)?(.+?)\.?$', linea)
        if m:
            salida.append([m.group(1), m.group(2).strip()])
    return salida


# ---------------------------------------------------------------------------
# RECORRIDO DE LAS ETAPAS
# ---------------------------------------------------------------------------

def contar_nodos(nodo):
    if nodo is None:
        return 0
    if isinstance(nodo, list):
        return sum(contar_nodos(x) for x in nodo)

    total = 1
    if isinstance(nodo, C.Assign):
        total += contar_nodos(nodo.expr)
    elif isinstance(nodo, C.PrintStatement):
        total += contar_nodos(nodo.expr)
    elif isinstance(nodo, C.IfStatement):
        total += contar_nodos(nodo.condition) + contar_nodos(nodo.if_body)
        total += contar_nodos(nodo.else_body or [])
    elif isinstance(nodo, C.WhileStatement):
        total += contar_nodos(nodo.condition) + contar_nodos(nodo.body)
    elif isinstance(nodo, (C.BinOp, C.Compare)):
        total += contar_nodos(nodo.left) + contar_nodos(nodo.right)
    elif isinstance(nodo, C.UnaryOp):
        total += contar_nodos(nodo.operand)
    return total


def arbol_a_dict(nodo):
    """Convierte el AST en algo que el navegador pueda dibujar."""

    def rama(etiqueta, clase, detalle='', hijos=None):
        return {'t': etiqueta, 'c': clase, 'd': detalle, 'h': hijos or []}

    def visitar(n):
        if isinstance(n, C.Assign):
            return rama('ASIGNACIÓN', 'stmt', n.var.name, [visitar(n.expr)])
        if isinstance(n, C.PrintStatement):
            return rama('IMPRIMIR', 'stmt', '', [visitar(n.expr)])
        if isinstance(n, C.IfStatement):
            hijos = [rama('condición', 'ctrl', '', [visitar(n.condition)]),
                     rama('entonces', 'ctrl', '',
                          [visitar(x) for x in n.if_body])]
            if n.else_body:
                hijos.append(rama('SINO', 'ctrl', '',
                                  [visitar(x) for x in n.else_body]))
            return rama('SI', 'ctrl', '', hijos)
        if isinstance(n, C.WhileStatement):
            return rama('MIENTRAS', 'ctrl', '', [
                rama('condición', 'ctrl', '', [visitar(n.condition)]),
                rama('cuerpo', 'ctrl', '', [visitar(x) for x in n.body])])
        if isinstance(n, C.Compare):
            return rama('COMPARACIÓN', 'op', n.op,
                        [visitar(n.left), visitar(n.right)])
        if isinstance(n, C.BinOp):
            return rama('OPERACIÓN', 'op', n.op,
                        [visitar(n.left), visitar(n.right)])
        if isinstance(n, C.UnaryOp):
            return rama('NEGATIVO', 'op', '-', [visitar(n.operand)])
        if isinstance(n, C.Variable):
            return rama('variable', 'hoja', n.name)
        if isinstance(n, C.String):
            return rama('texto', 'hoja', '"%s"' % n.value)
        if isinstance(n, C.Number):
            return rama('número', 'hoja', str(n.value))
        return rama(type(n).__name__, 'hoja')

    return rama('PROGRAMA', 'prog', 'INICIO … FIN',
                [visitar(x) for x in (nodo or [])])


def cuadruplas_a_lista(cuadruplas):
    salida = []
    for c in cuadruplas:
        op, a1, a2, destino = c.tupla()
        salida.append({
            'op': op,
            'a1': '—' if a1 is None else str(a1),
            'a2': '—' if a2 is None else str(a2),
            'dest': '—' if destino is None else str(destino),
            'texto': c.texto(),
        })
    return salida


def espiar_fases(optimizador):
    """Envuelve los metodos de cada fase para guardar el codigo que deja cada
    una. No cambia lo que hacen, solo anota su resultado."""
    instantaneas = []
    profundidad = [0]
    prefijos = ('propagar_', 'eliminar_', 'limpiar_')

    for nombre in dir(optimizador):
        if not nombre.startswith(prefijos):
            continue
        original = getattr(optimizador, nombre)
        if not callable(original):
            continue

        def envoltura(*args, _f=original, **kwargs):
            profundidad[0] += 1
            try:
                resultado = _f(*args, **kwargs)
            finally:
                profundidad[0] -= 1
            if profundidad[0] == 0 and isinstance(resultado, list):
                instantaneas.append([c.texto() for c in resultado])
            return resultado

        setattr(optimizador, nombre, envoltura)
    return instantaneas


CANDADO = threading.Lock()


def compilar(fuente):
    """El lexer y el parser de PLY guardan estado global, asi que dos
    peticiones a la vez no deben compilar al mismo tiempo."""
    with CANDADO:
        return _compilar(fuente)


def _compilar(fuente):
    """Recorre las etapas y devuelve todo lo que produjeron."""

    d = {
        'fuente': fuente, 'tokens': [], 'ast': None, 'nodos': 0,
        'errores': [], 'advertencias': [], 'tabla': [],
        'cuadruplas': [], 'optimizadas': [], 'fases': [], 'tecnicas': {},
        'comp': None, 'codigo_py': '', 'lineas_py': 0, 'desensamblado': '',
        'n_instrucciones': 0, 'bloques': 0,
        'salidas': [None, None, None], 'salidas_originales': [],
        'memoria': [], 'memoria_original': [],
        'mensajes': [], 'etapa': 0, 'ms': 0.0,
        'fallo': None, 'coinciden': None,
        'lineas': len(fuente.strip().split('\n')) if fuente.strip() else 0,
        'producciones': len(C.parser.productions) - 1,
        'version_py': '.'.join(str(n) for n in sys.version_info[:3]),
        'n_tipos': len(C.tokens),
    }
    inicio = time.perf_counter()

    try:
        # ANALISIS LEXICO
        C.hubo_error = False
        C.lexer.lineno = 1
        C.lexer.input(fuente)
        captura = io.StringIO()
        with contextlib.redirect_stdout(captura):
            while True:
                tok = C.lexer.token()
                if not tok:
                    break
                d['tokens'].append([tok.type, repr(tok.value), tok.lineno])
        d['mensajes'] += [l.strip() for l in captura.getvalue().split('\n')
                          if l.strip()]
        if C.hubo_error:
            d['fallo'] = 'Hay errores léxicos en el programa.'
            return terminar(d, inicio)
        d['etapa'] = 1

        # ANALISIS SINTACTICO
        C.hubo_error = False
        C.lexer.lineno = 1
        captura = io.StringIO()
        with contextlib.redirect_stdout(captura):
            ast = C.parser.parse(fuente, lexer=C.lexer)
        d['mensajes'] += [l.strip() for l in captura.getvalue().split('\n')
                          if l.strip()]
        if ast is None or C.hubo_error:
            d['fallo'] = 'El programa no se analizó por un error de sintaxis.'
            return terminar(d, inicio)
        d['ast'] = arbol_a_dict(ast)
        d['nodos'] = contar_nodos(ast)
        d['etapa'] = 2

        # ETAPA 1. SEMANTICO
        C.analizar_semantica(ast)
        d['errores'] = list(C.errores)
        d['advertencias'] = list(C.advertencias)
        d['tabla'] = [{
            'nombre': nombre, 'tipo': s['tipo'], 'linea': s['linea'],
            'lecturas': s['lecturas'],
            'valor': '—' if s.get('valor') is None else repr(s['valor']),
        } for nombre, s in C.tabla_simbolos.items()]
        if d['errores']:
            d['fallo'] = ('El análisis semántico encontró errores, no se '
                          'genera representación intermedia.')
            return terminar(d, inicio)
        d['etapa'] = 3

        # ETAPA 2. REPRESENTACION INTERMEDIA
        generador_tac = C.GeneradorTAC()
        cuadruplas = generador_tac.generar_programa(ast)
        # Una variable llamada t1 viaja como t1_ para no chocar con los
        # temporales. En la memoria se muestra con el nombre del programa.
        propios = {v: k for k, v in generador_tac.renombradas.items()}
        d['cuadruplas'] = cuadruplas_a_lista(cuadruplas)
        d['etapa'] = 4

        # ETAPA 3. OPTIMIZACION
        optimizador = C.OptimizadorTAC(cuadruplas)
        instantaneas = espiar_fases(optimizador)
        captura = io.StringIO()
        with contextlib.redirect_stdout(captura):
            optimizadas = optimizador.optimizar(mostrar_fases=True)
        d['optimizadas'] = cuadruplas_a_lista(optimizadas)
        d['tecnicas'] = dict(optimizador.aplicadas)
        for linea in captura.getvalue().split('\n'):
            if '[OK]' in linea:
                cuerpo = linea.split('[OK]', 1)[1].strip()
                izquierda, derecha = cuerpo.rsplit('->', 1)
                partes = izquierda.strip().rsplit(' ', 1)
                d['fases'].append({'nombre': partes[0].strip(),
                                   'antes': int(partes[-1]),
                                   'despues': int(derecha.strip()),
                                   'codigo': None})
        if len(instantaneas) == len(d['fases']):
            for fase, codigo in zip(d['fases'], instantaneas):
                fase['codigo'] = codigo
        d['etapa'] = 5

        # ETAPA 4. COMPARACION
        originales = len(cuadruplas)
        finales = len(optimizadas)
        eliminadas = originales - finales
        simplificadas = sum(optimizador.aplicadas.get(k, 0)
                            for k in ('O2', 'O3', 'O4'))
        d['comp'] = {
            'originales': originales, 'optimizadas': finales,
            'eliminadas': eliminadas, 'simplificadas': simplificadas,
            'porcentaje': (eliminadas / originales * 100) if originales else 0,
        }

        # ETAPA 5. BYTECODE, SOLO DESDE LAS CUADRUPLAS OPTIMIZADAS
        generador = C.GeneradorPythonBytecode(optimizadas)
        d['codigo_py'] = generador.generar_codigo_fuente().rstrip()
        d['lineas_py'] = len(d['codigo_py'].split('\n'))
        d['bloques'] = max(1, d['codigo_py'].count('_bloque =='))
        objeto = generador.generar_objeto_codigo()
        volcado = io.StringIO()
        with contextlib.redirect_stdout(volcado):
            dis.dis(objeto)
        d['desensamblado'] = volcado.getvalue().rstrip()
        d['n_instrucciones'] = len(list(dis.get_instructions(objeto)))
        d['etapa'] = 6

        # LAS TRES EJECUCIONES
        d['salidas'][0] = C.ejecutar_arbol(ast)
        salida_cuadruplas, memoria = C.ejecutar_cuadruplas(optimizadas)
        d['salidas'][1] = salida_cuadruplas
        d['salidas'][2] = C.ejecutar_bytecode(objeto, mostrar=False)[0]
        d['memoria'] = [[propios.get(n, n), C.formatear(v)] for n, v in memoria.items()
                        if not C.es_temporal(n)]
        d['coinciden'] = d['salidas'][0] == d['salidas'][1] == d['salidas'][2]

        # Las originales se ejecutan aparte para la etapa 4
        salida_original, memoria_original = C.ejecutar_cuadruplas(cuadruplas)
        d['salidas_originales'] = salida_original
        d['memoria_original'] = [[propios.get(n, n), C.formatear(v)]
                                 for n, v in memoria_original.items()
                                 if not C.es_temporal(n)]
        d['etapa'] = 7

    except (ArithmeticError, NameError, RuntimeError) as fallo:
        # El programa compilo bien pero se detuvo al ejecutarse
        d['fallo'] = 'El programa se detuvo al ejecutarse: %s.' % fallo
    except Exception as fallo:
        d['fallo'] = '%s: %s' % (type(fallo).__name__, fallo)

    return terminar(d, inicio)


def terminar(d, inicio):
    d['ms'] = (time.perf_counter() - inicio) * 1000
    for i, s in enumerate(d['salidas']):
        if s is None:
            d['salidas'][i] = []
    return d


def resumen_de_casos():
    """Compila todos los casos de prueba y devuelve una fila por caso."""
    filas = []
    for nombre, codigo in casos_de_prueba().items():
        d = compilar(codigo)
        comp = d['comp'] or {}
        filas.append({
            'nombre': nombre, 'lineas': d['lineas'],
            'codigos': sorted(set(re.findall(r'\[([EA]\d+)\]',
                                             ' '.join(d['errores'] +
                                                      d['advertencias'])))),
            'tokens': len(d['tokens']), 'nodos': d['nodos'],
            'errores': len(d['errores']), 'advertencias': len(d['advertencias']),
            'originales': len(d['cuadruplas']), 'optimizadas': len(d['optimizadas']),
            'porcentaje': comp.get('porcentaje'),
            'instrucciones': d['n_instrucciones'],
            'salida': d['salidas'][0], 'coinciden': d['coinciden'],
            'etapa': d['etapa'], 'fallo': d['fallo'], 'ms': d['ms'],
        })
    return filas


ACENTOS = {
    'aritmeticas': 'aritméticas', 'propagacion': 'propagación',
    'codigo': 'código', 'simplificacion': 'simplificación',
    'semanticos': 'semánticos', 'diagnosticos': 'diagnósticos',
    'semantico': 'semántico', 'analisis': 'análisis',
    'ejecucion': 'ejecución', 'compilacion': 'compilación',
    'operacion': 'operación', 'condicion': 'condición',
}
MAYUSCULAS = {'SI', 'SINO', 'MIENTRAS', 'INICIO', 'FIN', 'IMPRIMIR'}

# Solo se usan si el compilador no trae un comentario encima del caso.
DESCRIPCION_BASE = {
    'PROGRAMA': 'El programa que pide el enunciado: calcula el promedio de '
                'cuatro notas dentro de un MIENTRAS y decide con un SI - SINO '
                'si el alumno aprueba.',
    'ARITMETICA': 'Expresiones con varios operadores y asignaciones '
                  'encadenadas; todos los valores se conocen en compilación.',
    'CONSTANTES': 'Cada variable depende de la anterior, así que la '
                  'propagación y el plegado resuelven todo antes de ejecutar.',
    'CON_ERRORES': 'Un programa con errores de tipos, una división entre cero '
                   'y una variable sin declarar. La compilación se detiene en '
                   'el análisis semántico.',
}


def nombre_bonito(titulo):
    """'6. ANIDAMIENTO PROFUNDO' -> '6. Anidamiento profundo'."""
    palabras = []
    for palabra in titulo.split():
        if palabra in MAYUSCULAS:
            palabras.append(palabra)
            continue
        minuscula = palabra.lower()
        palabras.append(ACENTOS.get(minuscula, minuscula))
    texto = ' '.join(palabras)
    for i, letra in enumerate(texto):
        if letra.isalpha():
            return texto[:i] + letra.upper() + texto[i + 1:]
    return texto


def descripcion_de(variable, texto):
    """Junta el bloque de comentarios que esta justo encima de
    VARIABLE = \"\"\" y le quita la linea del titulo."""
    marca = '\n%s = """' % variable
    pos = texto.find(marca)
    if pos < 0:
        return ''
    lineas = texto[:pos].split('\n')
    bloque = []
    while lineas and not lineas[-1].strip():
        lineas.pop()
    while lineas and lineas[-1].startswith('#'):
        bloque.insert(0, lineas.pop()[1:].strip())
    if not bloque:
        return ''
    primera = re.sub(r'^(\d+\.\s*)?[A-Z0-9 \-]+(,\s*|$)', '', bloque[0])
    resto = [primera] + bloque[1:]
    texto = ' '.join(x for x in resto if x).strip()
    if texto and texto[0].islower():
        texto = texto[0].upper() + texto[1:]
    if texto and not texto.endswith('.'):
        texto += '.'
    return texto or DESCRIPCION_BASE.get(variable, '')


def leer_casos():
    """Lee del bloque principal del compilador las llamadas
    procesar(VARIABLE, "TITULO"), en el mismo orden. Asi cualquier caso
    nuevo que se agregue al compilador aparece solo en la interfaz."""
    texto = getattr(C, '__texto_fuente__', '')
    casos, descripciones = {}, {}
    for variable, titulo in re.findall(
            r'procesar\(\s*([A-Z_][A-Z_0-9]*)\s*,\s*"([^"]+)"', texto):
        codigo = getattr(C, variable, None)
        if not isinstance(codigo, str):
            continue
        nombre = nombre_bonito(titulo)
        casos[nombre] = codigo.strip()
        descripciones[nombre] = descripcion_de(variable, texto)
    if not casos:
        for variable, nombre in [('PROGRAMA', 'Programa del enunciado'),
                                 ('ARITMETICA', '1. Operaciones aritméticas'),
                                 ('SI_SINO', '2. Estructura SI - SINO'),
                                 ('CONSTANTES', '3. Plegado y propagación'),
                                 ('CODIGO_MUERTO', '4. Código muerto'),
                                 ('CON_ERRORES', '5. Errores semánticos')]:
            if isinstance(getattr(C, variable, None), str):
                casos[nombre] = getattr(C, variable).strip()
                descripciones[nombre] = ''
    return casos, descripciones


def casos_de_prueba():
    return leer_casos()[0]


def respuesta_api(ruta, cuerpo=''):
    """Lo que responde cada direccion /api/, ya convertido a JSON. La usan
    el servidor local de este archivo y la version web (web/trabajador.js),
    asi las dos responden lo mismo. Devuelve None si la direccion no existe."""
    if ruta.startswith('/api/compilar'):
        peticion = json.loads(cuerpo or '{}')
        datos = compilar(peticion.get('fuente', ''))
    elif ruta.startswith('/api/casos'):
        datos = casos_de_prueba()
    elif ruta.startswith('/api/descripciones'):
        datos = leer_casos()[1]
    elif ruta.startswith('/api/todos'):
        datos = resumen_de_casos()
    elif ruta.startswith('/api/catalogo'):
        datos = catalogo_de_codigos()
    else:
        return None
    return json.dumps(datos, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
# PAGINA
# ---------------------------------------------------------------------------

PAGINA = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mini Compilador de Notas</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Silkscreen:wght@400;700&family=Space+Grotesk:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
<style>
:root{
  --ink:#1E1B24; --ink2:#4B4754; --muted:#807A88;
  --paper:#F7EFDF; --grid:rgba(30,27,36,.07);
  --card:#FFFDF8; --cream:#F3EAD7; --cream2:#FAF5EA;

  --pink:#FFB9CD;   --pink-s:#FFE6EE;
  --butter:#FFE07A; --butter-s:#FFF5CC;
  --mint:#9DE5C8;   --mint-s:#DFF7EC;
  --sky:#A9D3FF;    --sky-s:#E3F0FF;
  --lilac:#CFBBFF;  --lilac-s:#F0E9FF;
  --peach:#FFC79F;  --peach-s:#FFEBDD;

  --red:#FF6B6B; --yellow:#FFD23F; --green:#3FCC9F;
  --ok:#0E8A5F; --bad:#D6334B; --warn:#B86E00;

  --pixel:'Silkscreen','Courier New',monospace;
  --sans:'Space Grotesk','Segoe UI',system-ui,-apple-system,Arial,sans-serif;
  --mono:'JetBrains Mono','Cascadia Mono',Consolas,'DejaVu Sans Mono',monospace;

  --r:16px; --r-s:10px;
  --b:2.5px solid var(--ink); --b2:2px solid var(--ink);
  --sh:5px 5px 0 var(--ink); --sh-s:3px 3px 0 var(--ink);
  --gap:28px;
}
*{box-sizing:border-box;margin:0;padding:0}
code,pre,textarea,.code,.editor,.tbl,.tok,.term,.outline,.nd{font-variant-ligatures:none;font-feature-settings:'liga' 0,'calt' 0}
html{scroll-behavior:smooth}
body{
  font-family:var(--sans);color:var(--ink);font-size:15px;line-height:1.55;
  background-color:var(--paper);
  background-image:linear-gradient(var(--grid) 1px,transparent 1px),
                   linear-gradient(90deg,var(--grid) 1px,transparent 1px);
  background-size:26px 26px;
  min-height:100vh;
}
button{font:inherit;color:inherit;cursor:pointer;background:none;border:0}
::selection{background:var(--butter)}
::-webkit-scrollbar{width:12px;height:12px}
::-webkit-scrollbar-track{background:transparent}
::-webkit-scrollbar-thumb{background:var(--ink);border:4px solid var(--cream2);border-radius:20px}

/* =============================================================== LAYOUT */
.app{display:grid;grid-template-columns:292px minmax(0,1fr);gap:34px;padding:26px 34px 26px 26px;max-width:1680px;margin:0 auto}
#main{min-width:0;padding-bottom:40px}
.stack{display:flex;flex-direction:column;gap:var(--gap)}
.g2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--gap);align-items:start}
.g3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:var(--gap);align-items:start}
.g-wide{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(0,1fr);gap:var(--gap);align-items:start}
.stretch{align-items:stretch}

/* ============================================================== VENTANA */
.win{background:var(--card);border:var(--b);border-radius:var(--r);box-shadow:var(--sh);overflow:hidden;position:relative;min-width:0}
.win > .bar{
  display:flex;align-items:center;gap:12px;padding:10px 16px;min-height:46px;
  border-bottom:var(--b);background:var(--butter);
}
.dots{display:flex;gap:7px;flex:0 0 auto}
.dots i{width:13px;height:13px;border-radius:50%;border:2px solid var(--ink);display:block}
.dots i:nth-child(1){background:var(--red)}
.dots i:nth-child(2){background:var(--yellow)}
.dots i:nth-child(3){background:var(--green)}
.win .ttl{font-family:var(--pixel);font-size:13px;letter-spacing:.04em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.win .meta{margin-left:auto;display:flex;gap:8px;align-items:center;flex-wrap:wrap;justify-content:flex-end}
.win > .body{padding:24px}
.win > .body.flush{padding:0}
.c-pink  > .bar{background:var(--pink)}
.c-butter> .bar{background:var(--butter)}
.c-mint  > .bar{background:var(--mint)}
.c-sky   > .bar{background:var(--sky)}
.c-lilac > .bar{background:var(--lilac)}
.c-peach > .bar{background:var(--peach)}
.c-white > .bar{background:var(--card)}

.tag{font-family:var(--mono);font-size:11px;font-weight:600;padding:3px 9px;border:var(--b2);border-radius:999px;background:var(--card);white-space:nowrap}
.tag.dark{background:var(--ink);color:var(--butter)}
.tag.ok{background:var(--mint-s)}
.tag.bad{background:var(--pink-s);color:var(--bad)}
.tag.warn{background:var(--butter-s)}

/* sticker */
.spark{position:absolute;width:34px;height:34px;pointer-events:none;z-index:2}
.spark path{stroke:var(--ink);stroke-width:1.6;stroke-linejoin:round}

/* ============================================================== LATERAL */
#side{position:sticky;top:26px;height:calc(100vh - 52px);display:flex;flex-direction:column}
#side > .bar{background:var(--pink)}
.brand{display:flex;gap:13px;align-items:center;padding:18px 18px 16px;border-bottom:2px dashed var(--ink)}
.cube{width:46px;height:46px;flex:0 0 46px;border:var(--b);border-radius:12px;background:var(--ink);display:grid;place-items:center;box-shadow:var(--sh-s)}
.cube svg{width:24px;height:24px;stroke:var(--butter)}
.brand h1{font-family:var(--pixel);font-size:17px;line-height:1.05;letter-spacing:.02em}
.brand p{font-family:var(--mono);font-size:11px;color:var(--ink2);margin-top:4px}

.storage{padding:14px 18px 16px;border-bottom:2px dashed var(--ink)}
.storage .row{display:flex;justify-content:space-between;font-family:var(--mono);font-size:11px;margin-bottom:8px}
.storage .row b{font-weight:700}
.segs{display:flex;height:16px;border:var(--b2);border-radius:6px;overflow:hidden;background:var(--cream)}
.segs i{flex:1;border-right:1.5px solid var(--ink);background:var(--cream);transition:background .25s}
.segs i:last-child{border-right:0}
.segs i.on.analisis{background:var(--sky)}
.segs i.on.inicio{background:var(--butter)}
.segs i.on.traduccion{background:var(--lilac)}
.segs i.on.resultado{background:var(--mint)}
.segs i.on.err{background:var(--red)}
.legend{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:9px;font-family:var(--mono);font-size:10px;color:var(--ink2)}
.legend span{display:flex;align-items:center;gap:5px}
.legend span::before{content:'';width:9px;height:9px;border:1.5px solid var(--ink);border-radius:2px;background:var(--c)}

#nav{flex:1;overflow-y:auto;padding:6px 12px 12px}
.grp{font-family:var(--pixel);font-size:10.5px;letter-spacing:.08em;color:var(--muted);margin:16px 8px 7px}
.it{
  width:100%;display:flex;align-items:center;gap:11px;text-align:left;
  padding:8px 10px;margin-bottom:4px;border:2px solid transparent;border-radius:12px;
  transition:transform .08s;
}
.it:hover{background:var(--cream2);border-color:var(--cream)}
.it .num{width:30px;height:30px;flex:0 0 30px;display:grid;place-items:center;border:var(--b2);border-radius:9px;background:var(--card);font-family:var(--mono);font-size:11px;font-weight:700}
.it .tx{flex:1;min-width:0;line-height:1.2}
.it .tx b{display:block;font-size:13.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.it .tx small{display:block;font-family:var(--mono);font-size:10px;color:var(--muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.it .bd{font-family:var(--mono);font-size:10.5px;font-weight:700;min-width:28px;text-align:center;padding:2px 7px;border:1.5px solid var(--ink);border-radius:999px;background:var(--card)}
.it.lock{opacity:.45}
.it.lock .bd{border-style:dashed}
.it.on{background:var(--butter);border-color:var(--ink);box-shadow:var(--sh-s)}
.it.on .num{background:var(--ink);color:var(--butter)}
.it.on.analisis{background:var(--sky)}
.it.on.traduccion{background:var(--lilac)}
.it.on.resultado{background:var(--mint)}
.it.err .bd{background:var(--red);color:#fff;border-color:var(--ink)}

.foot{padding:16px 18px 18px;border-top:var(--b);background:var(--cream2)}
.btn-run{
  width:100%;display:flex;align-items:center;justify-content:center;gap:10px;
  padding:13px;border:var(--b);border-radius:12px;background:var(--ink);color:var(--butter);
  font-family:var(--pixel);font-size:14px;letter-spacing:.06em;box-shadow:var(--sh-s);
  transition:transform .08s,box-shadow .08s;
}
.btn-run:hover{transform:translate(-1px,-1px);box-shadow:4px 4px 0 var(--ink)}
.btn-run:active{transform:translate(3px,3px);box-shadow:0 0 0 var(--ink)}
.btn-run kbd{font-family:var(--mono);font-size:10px;padding:1px 6px;border:1.5px solid var(--butter);border-radius:5px}
#estado{display:flex;align-items:center;gap:8px;justify-content:center;margin-top:11px;font-family:var(--mono);font-size:11px;color:var(--ink2)}
#estado::before{content:'';width:10px;height:10px;border-radius:50%;border:2px solid var(--ink);background:var(--cream)}
#estado.ok::before{background:var(--green)}
#estado.err::before{background:var(--red)}
#estado.run::before{background:var(--yellow);animation:pulso .7s infinite alternate}
@keyframes pulso{to{transform:scale(.6)}}

/* ============================================================== CABECERA */
.ftabs{display:flex;gap:8px;align-items:flex-end;margin:0 0 -2.5px 18px;position:relative;z-index:1;flex-wrap:wrap}
.ftab{
  font-family:var(--mono);font-size:11.5px;font-weight:600;padding:6px 14px 7px;
  border:var(--b);border-bottom:none;border-radius:11px 11px 0 0;background:var(--card);
  display:flex;align-items:center;gap:8px;
}
.ftab.nav{background:var(--cream2);color:var(--ink2)}
.ftab.nav:hover{background:var(--butter-s);color:var(--ink)}
.ftab.cur{padding-bottom:9px}
.ftab .x{font-size:10px;opacity:.55}

.hero > .body{display:flex;gap:30px;align-items:flex-end;justify-content:space-between;padding:28px 30px 30px}
.kicker{display:inline-block;font-family:var(--mono);font-size:11.5px;font-weight:700;letter-spacing:.08em;padding:4px 11px;border:var(--b2);border-radius:999px;background:var(--card);margin-bottom:14px}
.hero h2{font-family:var(--pixel);font-size:clamp(28px,3.6vw,44px);line-height:1;letter-spacing:.01em;font-weight:700}
.hero h2 .cursor{display:inline-block;width:.45em;height:.9em;background:var(--ink);margin-left:8px;vertical-align:-.08em;animation:blink 1s steps(1) infinite}
@keyframes blink{50%{opacity:0}}
.lead{font-size:15.5px;color:var(--ink2);max-width:72ch;margin-top:14px;line-height:1.65}
.hero .side-meta{display:flex;flex-direction:column;gap:8px;align-items:flex-end;flex:0 0 auto}

/* ============================================================ KPI */
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:20px}
.stat{background:var(--card);border:var(--b);border-radius:14px;box-shadow:var(--sh-s);padding:16px 18px;min-width:0}
.stat .lb{display:flex;align-items:center;gap:8px;font-family:var(--mono);font-size:10.5px;font-weight:700;letter-spacing:.08em;color:var(--ink2)}
.stat .lb::before{content:'';width:10px;height:10px;border-radius:3px;border:1.5px solid var(--ink);background:var(--c,var(--butter))}
.stat .vl{font-family:var(--mono);font-size:30px;font-weight:700;letter-spacing:-.02em;margin-top:8px;line-height:1.1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.stat .nt{font-size:12.5px;color:var(--muted);margin-top:5px}

/* ============================================================ CÓDIGO */
.code{font-family:var(--mono);font-size:13px;line-height:1.75;background:var(--card);overflow:auto;counter-reset:ln}
.code .ln{display:flex;min-width:max-content;padding-right:20px}
.code .ln:hover{background:var(--butter-s)}
.code .ln > i{font-style:normal;flex:0 0 52px;text-align:right;padding-right:14px;margin-right:16px;color:var(--muted);background:var(--cream2);border-right:2px solid var(--cream);user-select:none}
.code .ln > span{white-space:pre}
.code .ln:first-child > i{padding-top:12px}.code .ln:first-child > span{padding-top:12px}
.code .ln:last-child > i{padding-bottom:12px}.code .ln:last-child > span{padding-bottom:12px}
.code .ln.add{background:var(--mint-s)}
.code .ln.add > i{background:var(--mint);color:var(--ink)}
.code .ln.del{background:var(--pink-s)}
.code .ln.del > i{background:var(--pink);color:var(--ink)}
.code .ln.del > span{text-decoration:line-through;text-decoration-color:var(--bad);color:var(--ink2)}
.code .ln.lbl > span{font-weight:700}
.k{color:#2B3BD1;font-weight:700}
.kc{color:#8A2BD6;font-weight:700}
.s{color:#0B8A5B}
.n{color:#C25E00}
.l{color:#D0336B;font-weight:700}
.t{color:#6C55C8}
.o{color:#D0336B}
.cm{color:var(--muted);font-style:italic}
.op{color:#2B3BD1;font-weight:600}

/* ============================================================ EDITOR */
.editor{display:grid;grid-template-columns:56px minmax(0,1fr);height:480px;background:var(--card)}
.editor .gut{overflow:hidden;background:var(--cream2);border-right:2px solid var(--cream);font-family:var(--mono);font-size:14px;line-height:1.75;padding:16px 0;text-align:right;color:var(--muted);user-select:none}
.editor .gut div{padding-right:14px}
.editor .gut div.e{background:var(--red);color:#fff;font-weight:700}
.editor .gut div.w{background:var(--yellow);font-weight:700}
.editor .area{position:relative;min-width:0}
.editor pre,.editor textarea{
  position:absolute;inset:0;margin:0;border:0;padding:16px 20px;
  font-family:var(--mono);font-size:14px;line-height:1.75;letter-spacing:0;
  white-space:pre;overflow-wrap:normal;tab-size:4;
}
.editor pre{overflow:hidden;color:var(--ink);pointer-events:none}
.editor textarea{background:transparent;color:transparent;caret-color:var(--ink);resize:none;outline:none;overflow:auto}
.editor textarea::selection{background:rgba(255,210,63,.55);color:transparent}
.ed-foot{display:flex;gap:10px;align-items:center;padding:11px 16px;border-top:var(--b);background:var(--cream2);font-family:var(--mono);font-size:11.5px;color:var(--ink2);flex-wrap:wrap}
.ed-foot .sp{flex:1}
#winEditor.soltar .editor{outline:4px dashed var(--ink);outline-offset:-12px}
#winEditor.soltar .editor>*{opacity:.35}

.chipset{display:flex;flex-wrap:wrap;gap:10px}
.chip{
  font-family:var(--mono);font-size:12px;font-weight:600;padding:8px 14px;
  border:var(--b2);border-radius:999px;background:var(--card);box-shadow:2px 2px 0 var(--ink);
  transition:transform .08s,box-shadow .08s;white-space:nowrap
}
.chip:hover{transform:translate(-1px,-1px);box-shadow:3px 3px 0 var(--ink)}
.chip.on{background:var(--butter)}
.btn{
  font-family:var(--mono);font-size:12px;font-weight:700;padding:9px 15px;
  border:var(--b2);border-radius:10px;background:var(--card);box-shadow:var(--sh-s);
  display:inline-flex;align-items:center;gap:8px;transition:transform .08s,box-shadow .08s;
}
.btn:hover{transform:translate(-1px,-1px);box-shadow:4px 4px 0 var(--ink)}
.btn:active{transform:translate(3px,3px);box-shadow:0 0 0 var(--ink)}
.btn.y{background:var(--butter)}
.btn.sm{padding:5px 10px;font-size:11px;box-shadow:2px 2px 0 var(--ink)}

/* ============================================================ TABLAS */
.tbl-wrap{overflow:auto;max-height:520px}
table.tbl{width:100%;border-collapse:separate;border-spacing:0;font-family:var(--mono);font-size:12.5px}
.tbl th{position:sticky;top:0;z-index:1;background:var(--cream);text-align:left;font-size:10.5px;letter-spacing:.08em;padding:11px 16px;border-bottom:var(--b2);white-space:nowrap}
.tbl td{padding:10px 16px;border-bottom:1.5px solid var(--cream);white-space:nowrap}
.tbl tbody tr:hover td{background:var(--butter-s)}
.tbl td.idx{color:var(--muted);width:56px}
.tbl td.strong{font-weight:700}
.pill{display:inline-block;padding:2px 9px;border:1.5px solid var(--ink);border-radius:999px;font-size:11px;font-weight:600;background:var(--c,var(--card))}

/* ============================================================ BARRAS */
.bars{display:flex;flex-direction:column;gap:13px}
.bar-row{display:grid;grid-template-columns:150px minmax(0,1fr) 46px;gap:14px;align-items:center}
.bar-row .nm{font-family:var(--mono);font-size:11.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar-row .tr{height:18px;border:var(--b2);border-radius:6px;background:var(--cream2);overflow:hidden}
.bar-row .tr i{display:block;height:100%;background:var(--c,var(--lilac));border-right:2px solid var(--ink)}
.bar-row .tr i[style*="width:0%"]{border-right:0}
.bar-row .v{font-family:var(--mono);font-size:12px;font-weight:700;text-align:right}

.tech{display:grid;grid-template-columns:44px minmax(0,1fr) 120px 30px;gap:14px;align-items:center;padding:11px 0;border-bottom:1.5px dashed var(--cream)}
.tech:last-child{border-bottom:0}
.tech .cd{font-family:var(--mono);font-size:12px;font-weight:700;text-align:center;padding:3px 0;border:var(--b2);border-radius:8px;background:var(--card)}
.tech.obl .cd{background:var(--butter)}
.tech .nm{font-size:13.5px;font-weight:500;line-height:1.3}
.tech .nm small{display:block;font-family:var(--mono);font-size:10px;color:var(--muted);margin-top:2px;font-weight:400}
.tech .tr{height:14px;border:var(--b2);border-radius:5px;background:var(--cream2);overflow:hidden}
.tech .tr i{display:block;height:100%;background:var(--lilac)}
.tech .v{font-family:var(--mono);font-weight:700;text-align:right}
.tech.zero{opacity:.5}

/* ============================================================ FASES */
.steps{display:flex;flex-direction:column}
.step{display:grid;grid-template-columns:34px minmax(0,1fr) auto;gap:14px;align-items:center;padding:12px 0;position:relative}
.step:not(:last-child)::after{content:'';position:absolute;left:16px;top:46px;bottom:-12px;border-left:2px dashed var(--ink);opacity:.35}
.step .no{width:34px;height:34px;border:var(--b2);border-radius:50%;display:grid;place-items:center;font-family:var(--mono);font-size:12px;font-weight:700;background:var(--card);position:relative;z-index:1}
.step.act .no{background:var(--mint)}
.step .nm{font-size:13.5px;line-height:1.35}
.step .ct{font-family:var(--mono);font-size:12px;font-weight:700;padding:4px 11px;border:var(--b2);border-radius:999px;background:var(--cream2);white-space:nowrap}
.step.act .ct{background:var(--mint-s)}

/* ============================================================ TABS */
.tabs{display:flex;gap:6px;flex-wrap:wrap}
.tb{font-family:var(--mono);font-size:11px;font-weight:700;padding:5px 11px;border:var(--b2);border-radius:8px;background:rgba(255,255,255,.55)}
.tb:hover{background:var(--card)}
.tb.on{background:var(--ink);color:var(--card)}
.pane{display:none}.pane.on{display:block}

/* ============================================================ AVISOS */
.msg{display:grid;grid-template-columns:auto minmax(0,1fr);gap:14px;align-items:start;padding:13px 16px;border:var(--b2);border-radius:12px;background:var(--card)}
.msg + .msg{margin-top:12px}
.msg .cd{font-family:var(--mono);font-size:11.5px;font-weight:700;padding:3px 9px;border:var(--b2);border-radius:8px}
.msg.err .cd{background:var(--red);color:#fff}
.msg.adv .cd{background:var(--yellow)}
.msg.inf .cd{background:var(--sky)}
.msg .tx{font-size:13.5px;line-height:1.5}
.msg .tx small{display:block;font-family:var(--mono);font-size:11px;color:var(--muted);margin-bottom:2px}

.verdict{display:flex;gap:22px;align-items:center;padding:26px 28px}
.verdict .big{width:68px;height:68px;flex:0 0 68px;border:var(--b);border-radius:18px;display:grid;place-items:center;font-size:34px;font-weight:700;box-shadow:var(--sh-s);background:var(--card)}
.verdict.ok .big{background:var(--mint)}
.verdict.bad .big{background:var(--red);color:#fff}
.verdict .lbl{font-family:var(--mono);font-size:11px;font-weight:700;letter-spacing:.1em;color:var(--ink2)}
.verdict h3{font-family:var(--pixel);font-size:clamp(18px,2vw,24px);line-height:1.15;margin-top:4px}
.verdict p{font-size:14px;color:var(--ink2);margin-top:8px;max-width:80ch}
.win.ok-bg{background:var(--mint-s)}
.win.bad-bg{background:var(--pink-s)}
.win.lil-bg{background:var(--lilac-s)}

.catalog{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px 18px}
.cat{display:grid;grid-template-columns:48px minmax(0,1fr) auto;gap:12px;align-items:center;padding:9px 12px;border:2px solid var(--cream);border-radius:10px;font-size:13px}
.cat .cd{font-family:var(--mono);font-size:11.5px;font-weight:700;text-align:center;padding:2px 0;border:1.5px solid var(--ink);border-radius:7px;background:var(--cream2)}
.cat.hit{border-color:var(--ink);background:var(--pink-s);box-shadow:2px 2px 0 var(--ink)}
.cat.hit.a{background:var(--butter-s)}
.cat.hit .cd{background:var(--red);color:#fff}
.cat.hit.a .cd{background:var(--yellow);color:var(--ink)}
.cat .ht{font-family:var(--mono);font-size:10.5px;font-weight:700}

/* ============================================================ ÁRBOL */
.tree-box{overflow:auto;padding:26px;max-height:640px;background:var(--cream2)}
.tree{min-width:max-content}
.tree ul{display:flex;justify-content:center;padding-top:24px;position:relative}
.tree > ul{padding-top:0}
.tree li{list-style:none;display:flex;flex-direction:column;align-items:center;position:relative;padding:24px 7px 0}
.tree li::before,.tree li::after{content:'';position:absolute;top:0;right:50%;width:50%;height:24px;border-top:2px solid var(--ink)}
.tree li::after{right:auto;left:50%;border-left:2px solid var(--ink)}
.tree li:only-child::before,.tree li:only-child::after{display:none}
.tree li:only-child{padding-top:0}
.tree li:first-child::before,.tree li:last-child::after{border:0 none}
.tree li:last-child::before{border-right:2px solid var(--ink);border-radius:0 9px 0 0}
.tree li:first-child::after{border-radius:9px 0 0 0}
.tree ul ul::before{content:'';position:absolute;top:0;left:50%;height:24px;border-left:2px solid var(--ink)}
.tree > ul > li{padding-top:0}
.nd{display:inline-flex;flex-direction:column;align-items:center;gap:2px;padding:6px 12px;border:var(--b2);border-radius:10px;background:var(--card);box-shadow:2px 2px 0 var(--ink);font-family:var(--mono);white-space:nowrap}
.nd b{font-size:10.5px;letter-spacing:.04em}
.nd span{font-size:12.5px}
.nd.prog{background:var(--ink);color:var(--butter)}
.nd.stmt{background:var(--butter)}
.nd.ctrl{background:var(--pink)}
.nd.op{background:var(--lilac)}
.nd.hoja{background:var(--mint)}

.outline{font-family:var(--mono);font-size:13px;line-height:1.95;padding:20px 24px;overflow:auto;max-height:640px}
.outline .r{display:flex;align-items:center;gap:8px;white-space:nowrap}
.outline .g{color:var(--muted);white-space:pre}
.outline .p{padding:0 8px;border:1.5px solid var(--ink);border-radius:6px;font-size:11px;font-weight:700}

/* ============================================================ TOKENS */
.tape{display:flex;flex-direction:column;gap:10px;padding:22px 24px;max-height:560px;overflow:auto}
.tape .row{display:grid;grid-template-columns:40px minmax(0,1fr);gap:14px;align-items:start}
.tape .row > i{font-style:normal;font-family:var(--mono);font-size:11px;color:var(--muted);text-align:right;padding-top:6px}
.tape .tk{display:flex;flex-wrap:wrap;gap:6px}
.tok{display:inline-flex;flex-direction:column;border:1.5px solid var(--ink);border-radius:8px;overflow:hidden;font-family:var(--mono);background:var(--c,var(--card))}
.tok b{font-size:12.5px;padding:3px 9px;font-weight:600}
.tok small{font-size:8.5px;letter-spacing:.06em;padding:1px 9px;border-top:1.5px solid var(--ink);background:rgba(255,255,255,.6)}

/* ============================================================ RESUMEN */
.pipe{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px}
@media (max-width:1100px){.pipe{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:640px){.pipe{grid-template-columns:minmax(0,1fr)}}
.pc{text-align:left;background:var(--card);border:var(--b);border-radius:14px;box-shadow:var(--sh-s);overflow:hidden;display:flex;flex-direction:column;transition:transform .08s,box-shadow .08s}
.pc:hover{transform:translate(-2px,-2px);box-shadow:6px 6px 0 var(--ink)}
.pc .top{display:flex;align-items:center;gap:10px;padding:9px 14px;border-bottom:var(--b2);background:var(--c)}
.pc .top .no{font-family:var(--mono);font-size:11px;font-weight:700}
.pc .top .st{margin-left:auto;width:22px;height:22px;border:var(--b2);border-radius:50%;display:grid;place-items:center;font-size:12px;font-weight:700;background:var(--card)}
.pc.ok .top .st{background:var(--green)}
.pc.bad .top .st{background:var(--red);color:#fff}
.pc .mid{padding:14px 16px 16px}
.pc .mid .nm{font-weight:700;font-size:14.5px}
.pc .mid .vl{font-family:var(--mono);font-size:24px;font-weight:700;margin-top:8px;letter-spacing:-.02em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pc .mid .ds{font-size:12px;color:var(--muted);margin-top:2px}
.pc.lock{opacity:.5}

.term{font-family:var(--mono);font-size:13px;line-height:1.95;padding:20px 24px}
.term .ok{color:var(--ok);font-weight:700}
.term .bad{color:var(--bad);font-weight:700}
.term .dim{color:var(--muted)}
.term .cur{display:inline-block;width:8px;height:15px;background:var(--ink);vertical-align:-2px;animation:blink 1s steps(1) infinite}

.outs{display:flex;flex-direction:column;gap:10px}
.out-line{font-family:var(--mono);font-size:16px;font-weight:700;padding:12px 16px;border:var(--b2);border-radius:10px;background:var(--cream2);display:flex;gap:12px;align-items:center}
.out-line i{font-style:normal;font-size:11px;color:var(--muted);font-weight:600}
.empty-out{font-family:var(--mono);font-size:13px;color:var(--muted);padding:12px 0}

.gauge-n{font-family:var(--pixel);font-size:clamp(46px,6vw,74px);line-height:1}
.gauge{height:30px;border:var(--b);border-radius:10px;background:var(--cream2);overflow:hidden;margin:20px 0 16px}
.gauge i{display:block;height:100%;background:repeating-linear-gradient(135deg,var(--mint) 0 12px,#8BDDBC 12px 24px);border-right:var(--b)}
.formula{font-family:var(--mono);font-size:12.5px;padding:13px 16px;border:var(--b2);border-radius:10px;background:var(--cream2);line-height:1.7}

.kv{display:flex;flex-direction:column}
.kv .r{display:flex;justify-content:space-between;align-items:center;padding:13px 0;border-bottom:1.5px dashed var(--cream);font-size:14px}
.kv .r:last-child{border-bottom:0}
.kv .r b{font-family:var(--mono);font-size:17px;padding:2px 12px;border:var(--b2);border-radius:8px;background:var(--cream2);min-width:56px;text-align:center}

.note{font-size:13.5px;line-height:1.65;color:var(--ink2)}
.note b{color:var(--ink)}
.note + .note{margin-top:10px}

.lock-box{text-align:center;padding:54px 30px}
.lock-box .ic{width:74px;height:74px;margin:0 auto 18px;border:var(--b);border-radius:20px;background:var(--butter);display:grid;place-items:center;box-shadow:var(--sh-s)}
.lock-box .ic svg{width:34px;height:34px;stroke:var(--ink)}
.lock-box h3{font-family:var(--pixel);font-size:20px}
.lock-box p{color:var(--ink2);max-width:60ch;margin:10px auto 22px}

.pager{display:flex;justify-content:space-between;gap:16px;margin-top:6px}
.pager .btn{padding:12px 18px}
.pager .btn small{display:block;font-size:10px;color:var(--muted);font-weight:600}
.pager .btn span{text-align:left}
.pager .btn.next span{text-align:right}

.ref{display:flex;flex-direction:column;gap:16px}
.ref h4{font-family:var(--mono);font-size:10.5px;letter-spacing:.1em;color:var(--muted);margin-bottom:8px}
.ref .chipset{gap:7px}
.ref code{font-family:var(--mono);font-size:12px;padding:3px 9px;border:1.5px solid var(--ink);border-radius:7px;background:var(--cream2)}

.zoom{display:flex;gap:6px;align-items:center}

.checks{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.chk{display:flex;gap:14px;align-items:flex-start;text-align:left;padding:14px 16px;border:var(--b2);border-radius:12px;background:var(--card);box-shadow:2px 2px 0 var(--ink);transition:transform .08s,box-shadow .08s}
.chk:hover{transform:translate(-1px,-1px);box-shadow:3px 3px 0 var(--ink)}
.chk .bx{width:26px;height:26px;flex:0 0 26px;border:var(--b2);border-radius:8px;display:grid;place-items:center;font-weight:700;background:var(--cream2)}
.chk.ok .bx{background:var(--green)}
.chk.bad .bx{background:var(--red);color:#fff}
.chk.off{opacity:.55}
.chk small{display:block;font-family:var(--mono);font-size:10px;font-weight:700;letter-spacing:.08em;color:var(--muted)}
.chk b{display:block;font-size:14px;margin-top:1px}
.chk em{display:block;font-style:normal;font-size:12.5px;color:var(--ink2);margin-top:3px}

.pairs{display:flex;flex-direction:column;gap:16px}
.pair{display:grid;grid-template-columns:220px minmax(0,1fr);gap:16px;align-items:center}
.pair .nm{font-weight:600;font-size:13.5px}
.pair .pb{display:flex;flex-direction:column;gap:5px}
.pair .b1,.pair .b2{display:flex;align-items:center;gap:10px}
.pair i{display:block;height:15px;border:var(--b2);border-radius:5px;min-width:3px}
.pair .b1 i{background:var(--lilac)}
.pair .b2 i{background:var(--mint)}
.pair span{font-family:var(--mono);font-size:12px;font-weight:700}
@media (max-width:1100px){.checks{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:640px){.checks{grid-template-columns:minmax(0,1fr)}.pair{grid-template-columns:minmax(0,1fr)}}

/* ============================================================ RESPONSIVE */
@media (max-width:1280px){
  .g-wide{grid-template-columns:minmax(0,1fr)}
  .g3{grid-template-columns:minmax(0,1fr)}
}
@media (max-width:1100px){
  .g2{grid-template-columns:minmax(0,1fr)}
}
@media (max-width:900px){
  .app{grid-template-columns:minmax(0,1fr);padding:16px;gap:24px}
  #side{position:static;height:auto}
  #nav{max-height:none}
  .hero > .body{flex-direction:column;align-items:flex-start}
  .hero .side-meta{align-items:flex-start}
  .bar-row{grid-template-columns:100px minmax(0,1fr) 40px}
  .tech{grid-template-columns:40px minmax(0,1fr) 30px}.tech .tr{display:none}
}
</style>
</head>
<body>

<div class="app">
  <aside id="side" class="win">
    <div class="bar"><div class="dots"><i></i><i></i><i></i></div><span class="ttl">explorador</span></div>
    <div class="brand">
      <div class="cube"><svg viewBox="0 0 24 24" fill="none" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="8 6 3 12 8 18"/><polyline points="16 6 21 12 16 18"/></svg></div>
      <div><h1>MINI<br>COMPILADOR</h1><p>notas · II parcial</p></div>
    </div>
    <div class="storage">
      <div class="row"><span>pipeline</span><b id="progTxt">0 / 9 etapas</b></div>
      <div class="segs" id="segs"></div>
      <div class="legend">
        <span style="--c:var(--butter)">entrada</span>
        <span style="--c:var(--sky)">análisis</span>
        <span style="--c:var(--lilac)">traducción</span>
        <span style="--c:var(--mint)">resultado</span>
      </div>
    </div>
    <nav id="nav"></nav>
    <div class="foot">
      <button class="btn-run" id="btnRun"><svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><polygon points="6 4 20 12 6 20"/></svg> COMPILAR <kbd>F5</kbd></button>
      <div id="estado">sin compilar</div>
    </div>
  </aside>

  <main id="main"></main>
</div>

<script>
/* ===================================================================
   DATOS FIJOS
   =================================================================== */
const IC = {
  resumen:'<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
  fuente:'<path d="M5 3h10l4 4v14H5z"/><path d="M9 11h6M9 15h6"/>',
  lock:'<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>'
};
const GRUPOS = {
  inicio:{n:'ENTRADA', c:'butter'},
  analisis:{n:'ANÁLISIS', c:'sky'},
  traduccion:{n:'TRADUCCIÓN', c:'lilac'},
  resultado:{n:'RESULTADO', c:'mint'}
};
const S = [
  {k:'resumen', g:'inicio', no:'00', t:'Resumen', sub:'panorama general', kick:'PANEL GENERAL', h:'¡HOLA, COMPILADOR!', min:-1,
   d:'Todo lo que produjo la última compilación en una sola vista. Cada tarjeta es una etapa del compilador: haz clic en cualquiera para ver su detalle.'},
  {k:'fuente', g:'inicio', no:'01', t:'Código fuente', sub:'editor y casos de prueba', kick:'ENTRADA', h:'CÓDIGO FUENTE', min:-1,
   d:'Escribe un programa en el lenguaje de notas o elige uno de los casos de prueba. Al compilar, el programa recorre todas las etapas de la barra izquierda.'},
  {k:'lexico', g:'analisis', no:'02', t:'Análisis léxico', sub:'fase previa · PLY Lex', kick:'FASE PREVIA', h:'ANÁLISIS LÉXICO', min:0,
   d:'PLY Lex recorre el texto de izquierda a derecha y lo parte en tokens: palabras reservadas, identificadores, números, textos y símbolos.'},
  {k:'sintactico', g:'analisis', no:'03', t:'Análisis sintáctico', sub:'fase previa · PLY Yacc', kick:'FASE PREVIA', h:'ANÁLISIS SINTÁCTICO', min:2,
   d:'PLY Yacc agrupa los tokens según la gramática con un analizador LALR(1) y construye el árbol de sintaxis abstracta (AST).'},
  {k:'semantico', g:'analisis', no:'04', t:'Análisis semántico', sub:'etapa 1 · símbolos y errores', kick:'ETAPA 1', h:'ANÁLISIS SEMÁNTICO', min:2,
   d:'Recorre el AST calculando tipos, llena la tabla de símbolos y reporta errores (E01–E12) y advertencias (A01–A05). Si hay errores, la compilación se detiene aquí.'},
  {k:'intermedia', g:'traduccion', no:'05', t:'Repr. intermedia', sub:'etapa 2 · TAC y cuádruplas', kick:'ETAPA 2', h:'REPRESENTACIÓN INTERMEDIA', min:4,
   d:'El AST se traduce a código de tres direcciones (TAC). Cada instrucción se guarda como una cuádrupla: (operador, argumento 1, argumento 2, destino).'},
  {k:'optimizacion', g:'traduccion', no:'06', t:'Optimización', sub:'etapa 3 · cinco técnicas', kick:'ETAPA 3', h:'OPTIMIZACIÓN', min:5,
   d:'Seis fases recorren las cuádruplas en orden; cada una deja el código listo para la siguiente. Las cinco técnicas obligatorias del enunciado van resaltadas.'},
  {k:'comparacion', g:'traduccion', no:'07', t:'Comparación', sub:'etapa 4 · original vs. optimizado', kick:'ETAPA 4', h:'COMPARACIÓN', min:5,
   d:'Se cuentan las instrucciones antes y después de optimizar, se calcula el porcentaje de reducción y se comprueba que ambas versiones impriman lo mismo.'},
  {k:'bytecode', g:'traduccion', no:'08', t:'Python bytecode', sub:'etapa 5 · desde la IR optimizada', kick:'ETAPA 5', h:'PYTHON BYTECODE', min:6,
   d:'Las cuádruplas optimizadas, y solo ellas, se traducen a código Python, se compilan con compile() y se desensamblan con el módulo dis.'},
  {k:'ejecucion', g:'resultado', no:'09', t:'Ejecución', sub:'tres caminos contrastados', kick:'VERIFICACIÓN', h:'EJECUCIÓN', min:7,
   d:'El mismo programa se ejecuta por tres caminos independientes. Si los tres imprimen exactamente lo mismo, las traducciones y la optimización son correctas.'},
  {k:'pruebas', g:'resultado', no:'10', t:'Todos los casos', sub:'banco de casos de prueba', kick:'BANCO DE PRUEBAS', h:'TODOS LOS CASOS', min:-1, extra:true,
   d:'Todos los casos de prueba del compilador compilados de una vez, para comparar cuántas cuádruplas genera cada uno, cuánto se reducen al optimizar y si los tres caminos de ejecución coinciden.'}
];
const NOMBRE_TEC = {
  O1:'Propagación de constantes', O2:'Plegado de constantes',
  O3:'Simplificación algebraica', O4:'Salto con condición constante',
  O5:'Eliminación de código inalcanzable', O6:'Propagación de copias',
  O7:'Eliminación de código muerto', O8:'Almacenamiento muerto dentro del bloque',
  O9:'Saltos y etiquetas sin uso'
};
const OBLIGATORIAS = ['O1','O2','O3','O5','O7'];
const LETRA_TEC = {O2:'A', O1:'B', O3:'C', O7:'D', O5:'E'};
const RESERVADAS = ['INICIO','FIN','MIENTRAS','SI','SINO','IMPRIMIR'];
const CAT_TOKEN = t =>
  RESERVADAS.includes(t) ? ['reservada','var(--pink)'] :
  t==='IDENTIFICADOR' ? ['identificador','var(--sky)'] :
  (t==='ENTERO'||t==='DECIMAL') ? ['número','var(--peach)'] :
  t==='CADENA' ? ['texto','var(--mint)'] :
  /PARENTESIS|LLAVE|PUNTO_COMA/.test(t) ? ['delimitador','var(--cream)'] :
  ['operador','var(--lilac)'];

/* ===================================================================
   ESTADO
   =================================================================== */
let D = null, casos = {}, casoActual = '', fuente = '', seccion = 'resumen';
let catalogo = [];
let TODOS = null;
let DESC = {};
const tabState = {};
let zoomArbol = .9;
let archivo = '';      // nombre del archivo abierto, vacio si es un caso
let base = '';         // texto al que vuelve "restaurar"
let respaldo = null;   // lo que habia antes de reemplazar un programa editado
let aviso = null;      // mensaje sobre el ultimo archivo

/* ===================================================================
   UTILIDADES
   =================================================================== */
const $ = s => document.querySelector(s);
const esc = t => String(t).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const svg = (d, extra='') => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '+extra+'>'+d+'</svg>';
const nombrePrograma = () => (archivo ? archivo.replace(/\.(nota|txt)$/i,'') : casoActual || 'programa') + (fuente!==base ? ' (editado)' : '');
const sec = k => S.find(x=>x.k===k);
const fmt = n => typeof n === 'number' ? n.toLocaleString('es-PE') : n;

function spark(color, style){
  return '<svg class="spark" style="'+style+'" viewBox="0 0 24 24"><path fill="'+color+'" d="M12 1.5C12.9 8.6 15.4 11.1 22.5 12C15.4 12.9 12.9 15.4 12 22.5C11.1 15.4 8.6 12.9 1.5 12C8.6 11.1 11.1 8.6 12 1.5Z"/></svg>';
}

/* resaltado de sintaxis: recorre el texto crudo y escapa por pedazos */
const LEX = {
  src:[[/^\/\/.*/,'cm'],[/^"[^"]*"/,'s'],[/^\b(?:MIENTRAS|SI|SINO)\b/,'kc'],[/^\b(?:INICIO|FIN|imprimir|IMPRIMIR)\b/,'k'],
       [/^\d+(?:\.\d+)?/,'n'],[/^(?:==|!=|>=|<=|[=+\-*\/<>])/,'o'],[/^[A-Za-z_]\w*/,null]],
  tac:[[/^"[^"]*"/,'s'],[/^'[^']*'/,'s'],[/^\b(?:ifFalse|if|goto)\b/,'kc'],[/^\bprint\b/,'k'],[/^\bL\d+\b/,'l'],[/^\bt\d+\b/,'t'],
       [/^\d+(?:\.\d+)?/,'n'],[/^(?:==|!=|>=|<=|[=+\-*\/<>])/,'o'],[/^[A-Za-z_]\w*/,null]],
  py:[[/^#.*/,'cm'],[/^'[^']*'/,'s'],[/^"[^"]*"/,'s'],[/^\b(?:if|elif|else|while|is|not|and|or|None|True|False)\b/,'kc'],[/^\bprint\b/,'k'],
      [/^\b_bloque\b/,'t'],[/^\d+(?:\.\d+)?/,'n'],[/^[A-Za-z_]\w*/,null]],
  dis:[[/^\([^)]*\)/,'s'],[/^\bL\d+\b/,'l'],[/^\b[A-Z][A-Z_]{2,}\b/,'op'],[/^\d+/,'n'],[/^[A-Za-z_]\w*/,null]]
};
function hl(linea, lang){
  const reglas = LEX[lang];
  if(!reglas) return esc(linea);
  let out = '', i = 0;
  while(i < linea.length){
    const resto = linea.slice(i);
    let hecho = false;
    for(const [re, cl] of reglas){
      const m = resto.match(re);
      if(m && m[0].length){
        out += cl ? '<span class="'+cl+'">'+esc(m[0])+'</span>' : esc(m[0]);
        i += m[0].length; hecho = true; break;
      }
    }
    if(!hecho){ out += esc(linea[i]); i++; }
  }
  return out;
}

/* lineas que desaparecen o aparecen entre dos listados (multiconjunto) */
function diferencias(antes, despues){
  const cuenta = l => { const c = {}; l.forEach(x=> c[x]=(c[x]||0)+1); return c; };
  const cD = cuenta(despues), cA = cuenta(antes);
  const del = new Set(), add = new Set();
  antes.forEach((l,i)=>{ if(cD[l]>0) cD[l]--; else del.add(i); });
  despues.forEach((l,i)=>{ if(cA[l]>0) cA[l]--; else add.add(i); });
  return {del, add};
}

/* ===================================================================
   COMPONENTES
   =================================================================== */
function win(o){
  return '<section class="win c-'+(o.c||'butter')+(o.cls?' '+o.cls:'')+'"'+(o.id?' id="'+o.id+'"':'')+(o.tabsId?' data-tabs="'+o.tabsId+'"':'')+'>'+
    '<div class="bar"><div class="dots"><i></i><i></i><i></i></div>'+
    '<span class="ttl">'+o.t+'</span>'+
    (o.meta ? '<div class="meta">'+o.meta+'</div>' : '')+
    '</div><div class="body'+(o.flush?' flush':'')+'">'+o.body+'</div>'+(o.extra||'')+'</section>';
}

function winTabs(o){
  const activa = tabState[o.id] && o.items.some(x=>x[0]===tabState[o.id]) ? tabState[o.id] : o.items[0][0];
  const botones = '<div class="tabs">'+o.items.map(x=>
    '<button class="tb'+(x[0]===activa?' on':'')+'" data-tab="'+x[0]+'">'+x[1]+'</button>').join('')+'</div>';
  const panes = o.items.map(x=>'<div class="pane'+(x[0]===activa?' on':'')+'" data-pane="'+x[0]+'">'+x[2]+'</div>').join('');
  return win({c:o.c, t:o.t, meta:(o.meta||'')+botones, body:panes, flush:o.flush, tabsId:o.id});
}

function stat(lb, vl, nt, c){
  return '<div class="stat" style="--c:var(--'+(c||'butter')+')"><div class="lb">'+lb+'</div>'+
         '<div class="vl" title="'+esc(vl)+'">'+esc(vl)+'</div>'+(nt?'<div class="nt">'+nt+'</div>':'')+'</div>';
}
const stats = arr => '<div class="stats">'+arr.join('')+'</div>';

function codeBlock(lineas, lang, o={}){
  const marcas = o.marcas || {};
  return '<div class="code" style="max-height:'+(o.max||520)+'px">'+lineas.map((l,i)=>{
    let cl = marcas[i] || '';
    if(lang==='tac' && /^L\d+:$/.test(l)) cl += ' lbl';
    return '<div class="ln '+cl+'"><i>'+(i+1)+'</i><span>'+(hl(l,lang)||' ')+'</span></div>';
  }).join('')+'</div>';
}

function tabla(cols, filas, o={}){
  let h = '<div class="tbl-wrap" style="max-height:'+(o.max||520)+'px"><table class="tbl"><thead><tr>';
  cols.forEach(c=> h += '<th>'+c+'</th>');
  h += '</tr></thead><tbody>';
  filas.forEach(f=>{
    h += '<tr>'+f.map((v,i)=>{
      if(v && typeof v === 'object' && 'html' in v) return '<td'+(v.cls?' class="'+v.cls+'"':'')+'>'+v.html+'</td>';
      const cls = (i===0 && o.idx) ? ' class="idx"' : (o.strong===i ? ' class="strong"' : '');
      return '<td'+cls+'>'+esc(v)+'</td>';
    }).join('')+'</tr>';
  });
  return h+'</tbody></table></div>';
}

function verdict(ok, lbl, titulo, texto, cls){
  return '<section class="win c-white '+(cls||(ok?'ok-bg':'bad-bg'))+'" style="box-shadow:var(--sh)">'+
    '<div class="verdict '+(ok?'ok':'bad')+'"><div class="big">'+(ok?'✓':'✕')+'</div>'+
    '<div><div class="lbl">'+lbl+'</div><h3>'+titulo+'</h3>'+(texto?'<p>'+texto+'</p>':'')+'</div></div></section>';
}

function msg(texto, tipo){
  const m = String(texto).match(/^\[([EA]\d+)\]\s*(?:l[ií]nea\s+(\d+):\s*)?(.*)$/i);
  const cod = m ? m[1] : (tipo==='err'?'ERR':'INFO');
  const linea = m && m[2] ? 'línea '+m[2] : '';
  const cuerpo = m ? m[3] : texto;
  return '<div class="msg '+tipo+'"><span class="cd">'+esc(cod)+'</span><div class="tx">'+
    (linea?'<small>'+linea+'</small>':'')+esc(cuerpo)+'</div></div>';
}

function bloqueado(k){
  let txt = 'Compila el programa para generar esta etapa.';
  let ir = 'fuente', irT = 'Ir al código fuente';
  if(D && D.errores && D.errores.length){
    txt = 'El análisis semántico encontró '+D.errores.length+' error'+(D.errores.length>1?'es':'')+', así que la compilación se detuvo antes de llegar aquí. Corrige el programa y vuelve a compilar.';
    ir = 'semantico'; irT = 'Ver los errores';
  } else if(D && D.fallo){ txt = D.fallo; }
  return win({c:'peach', t:'etapa_bloqueada', body:
    '<div class="lock-box"><div class="ic">'+svg(IC.lock)+'</div>'+
    '<h3>ESTA ETAPA NO SE GENERÓ</h3><p>'+esc(txt)+'</p>'+
    '<button class="btn y" data-go="'+ir+'">'+irT+' →</button></div>'});
}

/* ===================================================================
   ESTADO DE CADA ETAPA
   =================================================================== */
function alcanzada(s){
  if(s.min < 0) return true;
  if(!D) return false;
  if(s.k==='lexico') return D.tokens.length>0 || D.etapa>=1;
  return D.etapa >= s.min;
}
function conError(s){
  if(!D) return false;
  if(s.k==='lexico') return D.etapa===0 && !!D.fallo;
  if(s.k==='sintactico') return D.etapa===1 && !!D.fallo;
  if(s.k==='semantico') return D.errores.length>0;
  return false;
}
function insignia(s){
  if(!D) return '·';
  const v = {
    resumen: D.etapa>=7 ? (D.coinciden?'✓':'✕') : (D.fallo?'!':'·'),
    fuente: D.lineas,
    lexico: D.tokens.length,
    sintactico: D.nodos || (conError(s)?'✕':'·'),
    semantico: D.errores.length ? D.errores.length : (D.etapa>=3 ? D.tabla.length : '·'),
    intermedia: D.cuadruplas.length || '·',
    optimizacion: D.etapa>=5 ? D.optimizadas.length : '·',
    comparacion: D.comp ? Math.round(D.comp.porcentaje)+'%' : '·',
    bytecode: D.n_instrucciones || '·',
    ejecucion: D.etapa>=7 ? (D.coinciden?'3/3':'✕') : '·',
    pruebas: TODOS ? TODOS.length : Object.keys(casos).length
  };
  return v[s.k];
}

/* ===================================================================
   LATERAL
   =================================================================== */
function armarNav(){
  let h = '', g = '';
  S.forEach(s=>{
    if(s.g!==g){ g = s.g; h += '<div class="grp">'+GRUPOS[g].n+'</div>'; }
    h += '<button class="it '+s.g+'" data-go="'+s.k+'" data-it="'+s.k+'">'+
      '<span class="num">'+s.no+'</span>'+
      '<span class="tx"><b>'+s.t+'</b><small>'+s.sub+'</small></span>'+
      '<span class="bd" data-bd="'+s.k+'">·</span></button>';
  });
  $('#nav').innerHTML = h;
  $('#segs').innerHTML = S.filter(s=>s.k!=='resumen' && !s.extra).map(s=>'<i class="'+s.g+'" data-seg="'+s.k+'" title="'+s.t+'"></i>').join('');
}

function pintarNav(){
  let hechas = 0;
  S.forEach(s=>{
    const it = document.querySelector('[data-it="'+s.k+'"]');
    const ok = alcanzada(s), mal = conError(s);
    it.classList.toggle('on', s.k===seccion);
    it.classList.toggle('lock', !ok && !mal);
    it.classList.toggle('err', mal);
    document.querySelector('[data-bd="'+s.k+'"]').textContent = insignia(s);
    const seg = document.querySelector('[data-seg="'+s.k+'"]');
    if(seg){
      const lleno = D && (s.k==='fuente' ? true : (ok && !mal));
      seg.classList.toggle('on', !!(lleno || mal));
      seg.classList.toggle('err', mal);
      if(lleno && !mal) hechas++;
    }
  });
  $('#progTxt').textContent = hechas+' / 9 etapas';
}

/* ===================================================================
   VISTAS
   =================================================================== */
const V = {};

/* ---------------------------------------------------------- RESUMEN */
V.resumen = () => {
  if(!D) return '';
  const tarjetas = S.filter(s=>s.k!=='resumen' && !s.extra).map(s=>{
    const ok = alcanzada(s), mal = conError(s);
    const info = {
      fuente:[D.lineas, 'líneas de programa'],
      lexico:[D.tokens.length, 'tokens reconocidos'],
      sintactico:[D.nodos||'—', 'nodos en el AST'],
      semantico:[D.errores.length ? D.errores.length+' E' : D.tabla.length, D.errores.length ? 'errores encontrados' : 'símbolos en la tabla'],
      intermedia:[D.cuadruplas.length||'—', 'cuádruplas generadas'],
      optimizacion:[D.etapa>=5 ? D.cuadruplas.length+' → '+D.optimizadas.length : '—', 'instrucciones'],
      comparacion:[D.comp ? D.comp.porcentaje.toFixed(1)+' %' : '—', 'de reducción'],
      bytecode:[D.n_instrucciones||'—', 'instrucciones de pila'],
      ejecucion:[D.etapa>=7 ? (D.coinciden?'3 / 3':'✕') : '—', 'caminos que coinciden']
    }[s.k];
    const est = mal ? 'bad' : (ok ? 'ok' : 'lock');
    return '<button class="pc '+est+'" data-go="'+s.k+'" style="--c:var(--'+GRUPOS[s.g].c+')">'+
      '<div class="top"><span class="no">'+s.no+'</span><span class="ttl" style="font-family:var(--pixel);font-size:11px">'+GRUPOS[s.g].n.toLowerCase()+'</span>'+
      '<span class="st">'+(mal?'✕':(ok?'✓':''))+'</span></div>'+
      '<div class="mid"><div class="nm">'+s.t+'</div><div class="vl">'+esc(info[0])+'</div><div class="ds">'+info[1]+'</div></div></button>';
  }).join('');

  const L = [];
  L.push('<span class="dim">$</span> compilar '+esc(archivo || (casoActual||'programa')+'.nota'));
  const paso = (ok, txt) => L.push((ok?'<span class="ok">✔</span> ':'<span class="bad">✘</span> ')+txt);
  paso(D.etapa>=1, 'léxico ........ '+D.tokens.length+' tokens');
  if(D.etapa>=1) paso(D.etapa>=2, 'sintáctico .... '+(D.etapa>=2 ? D.nodos+' nodos' : 'error de sintaxis'));
  if(D.etapa>=2) paso(!D.errores.length, 'semántico ..... '+(D.errores.length ? D.errores.length+' error'+(D.errores.length>1?'es':'') : D.tabla.length+' símbolo'+(D.tabla.length!==1?'s':'')+', '+D.advertencias.length+' aviso'+(D.advertencias.length!==1?'s':'')));
  if(D.etapa>=4) paso(true, 'intermedia .... '+D.cuadruplas.length+' cuádruplas');
  if(D.etapa>=5) paso(true, 'optimización .. '+D.cuadruplas.length+' → '+D.optimizadas.length);
  if(D.etapa>=5) paso(true, 'comparación ... '+D.comp.porcentaje.toFixed(2)+' % menos');
  if(D.etapa>=6) paso(true, 'bytecode ...... '+D.n_instrucciones+' instrucciones');
  if(D.etapa>=7) paso(D.coinciden, 'ejecución ..... '+(D.coinciden?'los 3 caminos coinciden':'NO coinciden'));
  L.push('<span class="dim">listo en '+D.ms.toFixed(1)+' ms</span> <span class="cur"></span>');

  const salida = D.salidas[0] && D.salidas[0].length
    ? '<div class="outs">'+D.salidas[0].map((s,i)=>'<div class="out-line"><i>'+(i+1)+'</i>'+esc(s)+'</div>').join('')+'</div>'
    : '<div class="empty-out">'+(D.etapa>=7 ? 'El programa no imprimió nada.' : 'No hay salida: '+esc(D.fallo||'el programa no se ejecutó.'))+'</div>';

  return '<div class="stack">'+
    win({c:'sky', t:'etapas_del_compilador', meta:'<span class="tag">clic para ver el detalle</span>', body:'<div class="pipe">'+tarjetas+'</div>'})+
    '<div class="g2">'+
      win({c:'pink', t:'terminal', flush:true, body:'<div class="term">'+L.join('<br>')+'</div>'})+
      win({c:'mint', t:'salida_del_programa', meta: D.etapa>=7 ? '<span class="tag '+(D.coinciden?'ok':'bad')+'">'+(D.coinciden?'verificada 3/3':'no coincide')+'</span>':'', body:salida})+
    '</div>'+checklist()+'</div>';
};

function checklist(){
  const T = D.tecnicas || {};
  const obl = OBLIGATORIAS.filter(k=>T[k]>0);
  const items = [
    ['semantico','ETAPA 1','Análisis semántico', D.etapa>=2, D.etapa<2 ? 'no se llegó' : D.errores.length ? D.errores.length+' errores detectados' : 'tabla con '+D.tabla.length+' símbolos, sin errores', D.errores.length>0],
    ['intermedia','ETAPA 2','TAC y cuádruplas', D.etapa>=4, D.etapa>=4 ? D.cuadruplas.length+' cuádruplas generadas' : 'no generada', false],
    ['optimizacion','ETAPA 3','Cinco técnicas', D.etapa>=5, D.etapa>=5 ? obl.length+' de 5 actuaron en este programa ('+obl.map(k=>LETRA_TEC[k]).sort().join(', ')+')' : 'no aplicada', false],
    ['comparacion','ETAPA 4','Comparación y porcentaje', D.etapa>=5, D.comp ? D.comp.originales+' → '+D.comp.optimizadas+' · '+D.comp.porcentaje.toFixed(2)+' %' : 'sin datos', false],
    ['bytecode','ETAPA 5','Bytecode desde la IR optimizada', D.etapa>=6, D.etapa>=6 ? D.n_instrucciones+' instrucciones de pila' : 'no generado', false],
    ['ejecucion','VERIFICACIÓN','Los tres caminos coinciden', D.etapa>=7 && D.coinciden, D.etapa>=7 ? (D.coinciden?'árbol = cuádruplas = bytecode':'hay diferencias') : 'no ejecutado', D.etapa>=7 && !D.coinciden]
  ];
  return win({c:'butter', t:'checklist_del_enunciado', meta:'<span class="tag">'+items.filter(x=>x[3]&&!x[5]).length+' / '+items.length+' cumplidos</span>', body:
    '<div class="checks">'+items.map(x=>{
      const est = x[5] ? 'bad' : x[3] ? 'ok' : 'off';
      return '<button class="chk '+est+'" data-go="'+x[0]+'"><span class="bx">'+(est==='ok'?'✓':est==='bad'?'✕':'')+'</span>'+
        '<span><small>'+x[1]+'</small><b>'+x[2]+'</b><em>'+esc(x[4])+'</em></span></button>';
    }).join('')+'</div>'});
}

/* ----------------------------------------------------------- PRUEBAS */
V.pruebas = () => {
  if(!TODOS){
    fetch('/api/todos').then(r=>r.json()).then(t=>{ TODOS = t; if(seccion==='pruebas') ir('pruebas'); pintarNav(); });
    return win({c:'mint', t:'cargando', body:'<div class="note">Compilando todos los casos…</div>'});
  }
  const nombres = Object.keys(casos);
  const ok = TODOS.filter(t=>t.coinciden).length;
  const conIR = TODOS.filter(t=>t.originales);
  const totO = conIR.reduce((a,t)=>a+t.originales,0), totP = conIR.reduce((a,t)=>a+t.optimizadas,0);
  const maxQ = Math.max(1,...TODOS.map(t=>t.originales));

  const filas = TODOS.map((t,i)=>[
    {html:'<button class="btn sm" data-abrir="'+i+'">abrir</button>'},
    {html:'<b>'+esc(t.nombre)+'</b>'}, t.tokens,
    {html: (t.errores ? '<span class="pill" style="--c:var(--pink)">'+t.errores+' E</span>' : '<span class="pill" style="--c:var(--mint-s)">0 E</span>')+
           (t.advertencias ? ' <span class="pill" style="--c:var(--butter-s)">'+t.advertencias+' A</span>' : '')},
    t.originales || '—', t.optimizadas || '—',
    t.porcentaje==null ? '—' : t.porcentaje.toFixed(2)+' %',
    t.instrucciones || '—',
    t.salida && t.salida.length ? t.salida.join(' · ') : '—',
    {html: t.coinciden ? '<span class="pill" style="--c:var(--mint)">✓ 3/3</span>' : t.errores ? '<span class="pill" style="--c:var(--butter-s)">detenido (esperado)</span>' : '<span class="pill" style="--c:var(--red)">✕</span>'}
  ]);

  const barras = '<div class="pairs">'+TODOS.map(t=>
    '<div class="pair"><div class="nm">'+esc(t.nombre)+'</div><div class="pb">'+
      '<div class="b1"><i style="width:'+(t.originales/maxQ*100)+'%"></i><span>'+(t.originales||'—')+'</span></div>'+
      '<div class="b2"><i style="width:'+(t.optimizadas/maxQ*100)+'%"></i><span>'+(t.originales?t.optimizadas:'—')+'</span></div>'+
    '</div></div>').join('')+
    '<div class="legend" style="margin-top:6px"><span style="--c:var(--lilac)">originales</span><span style="--c:var(--mint)">optimizadas</span></div></div>';

  return '<div class="stack">'+
    stats([stat('CASOS', TODOS.length, 'programas de prueba','sky'),
           stat('VERIFICADOS', ok+' / '+TODOS.filter(t=>t.etapa>=7||!t.errores).length, 'compilan y los 3 caminos coinciden'+(TODOS.filter(t=>t.errores).length ? ' · '+TODOS.filter(t=>t.errores).length+' se detienen por errores, a propósito' : ''),'mint'),
           stat('CUÁDRUPLAS', totO+' → '+totP, 'suma de los casos que compilan','lilac'),
           stat('REDUCCIÓN GLOBAL', totO ? ((totO-totP)/totO*100).toFixed(1)+' %' : '—', 'sobre el total de cuádruplas','butter')])+
    win({c:'sky', t:'tabla_de_resultados', meta:'<span class="tag">abrir = cargar el caso en el editor</span>', flush:true,
         body:tabla(['','CASO','TOKENS','ERRORES','ORIG.','OPT.','REDUCCIÓN','BYTECODE','SALIDA','ESTADO'], filas, {max:640})})+
    win({c:'lilac', t:'cuádruplas_por_caso', body:barras})+
    '</div>';
};

/* ----------------------------------------------------------- FUENTE */
V.fuente = () => {
  const chips = Object.keys(casos).map((n,i)=>
    '<button class="chip'+(n===casoActual?' on':'')+'" data-caso="'+i+'">'+esc(n)+'</button>').join('');

  let notas = aviso ? msg(aviso.texto, aviso.tipo) : '';
  if(respaldo) notas += '<div style="margin:0 0 14px"><button class="btn sm" id="btnVolver">↶ recuperar lo que tenías escrito</button></div>';

  let mensajes = '';
  if(D && D.fuente===fuente){
    if(D.mensajes.length || (D.fallo && D.etapa<2)){
      mensajes = D.mensajes.map(m=>msg(m,'err')).join('');
      if(D.fallo && D.etapa<2) mensajes += msg(D.fallo,'err');
    } else if(D.errores.length){
      mensajes = msg('El programa es léxica y sintácticamente correcto, pero el análisis semántico encontró '+D.errores.length+' errores. Revísalos en la etapa 1.','err')+
                 '<div style="margin-top:14px"><button class="btn sm" data-go="semantico">Ver análisis semántico →</button></div>';
    } else {
      mensajes = msg('Sin errores léxicos, sintácticos ni semánticos. El programa llegó hasta la ejecución.','inf');
    }
  } else {
    mensajes = msg('Hay cambios sin compilar. Presiona F5 o Ctrl + Enter.','inf');
  }

  const ref = '<div class="ref">'+
    '<div><h4>ESTRUCTURA</h4><div class="chipset"><code>INICIO</code><code>…</code><code>FIN</code></div></div>'+
    '<div><h4>CONTROL</h4><div class="chipset"><code>SI (c) { }</code><code>SINO { }</code><code>MIENTRAS (c) { }</code></div></div>'+
    '<div><h4>INSTRUCCIONES</h4><div class="chipset"><code>x = expr;</code><code>imprimir(expr);</code><code>// comentario</code></div></div>'+
    '<div><h4>OPERADORES</h4><div class="chipset"><code>+ - * /</code><code>== !=</code><code>&gt; &gt;= &lt; &lt;=</code></div></div>'+
    '<div><h4>VALORES</h4><div class="chipset"><code>15</code><code>15.5</code><code>"texto"</code></div></div></div>';

  return '<div class="stack">'+
    win({c:'butter', t:'casos_de_prueba', meta:'<span class="tag">'+Object.keys(casos).length+' casos · elegir compila al instante</span>', body:'<div class="chipset">'+chips+'</div>'})+
    '<div class="g-wide">'+
      win({c:'sky', t:esc(archivo||'programa.nota'), flush:true, id:'winEditor',
           meta:'<button class="btn sm" id="btnOpen" title="Ctrl + O">↑ abrir</button><input type="file" id="fileIn" accept=".nota,.txt,text/plain" aria-label="Abrir un programa desde un archivo" hidden><button class="btn sm" id="btnReset">↺ restaurar</button><button class="btn sm" id="btnSave">↓ guardar .nota</button>',
           body:'<div class="editor"><div class="gut" id="gut"></div><div class="area"><pre id="hl"></pre>'+
                '<textarea id="ta" spellcheck="false" wrap="off" autocapitalize="off" autocomplete="off"></textarea></div></div>'+
                '<div class="ed-foot"><span id="edInfo">—</span><span class="sp"></span><span>Arrastra aquí un .nota o .txt</span><span>·</span><span>Tab = 4 espacios</span><span>·</span><span>Ctrl + Enter compila</span></div>'})+
      '<div class="stack">'+
        win({c:'pink', t:'mensajes', body:notas+mensajes})+
        win({c:'mint', t:'referencia_rápida', body:ref})+
      '</div>'+
    '</div></div>';
};

/* ----------------------------------------------------------- LÉXICO */
V.lexico = () => {
  if(!D || !alcanzada(sec('lexico'))) return bloqueado('lexico');
  const cuenta = {};
  D.tokens.forEach(t=> cuenta[t[0]] = (cuenta[t[0]]||0)+1);
  const orden = Object.entries(cuenta).sort((a,b)=>b[1]-a[1]);
  const max = orden.length ? orden[0][1] : 1;
  const cats = {};
  D.tokens.forEach(t=>{ const c = CAT_TOKEN(t[0])[0]; cats[c]=(cats[c]||0)+1; });

  const barras = '<div class="bars">'+orden.map(([t,n])=>
    '<div class="bar-row" style="--c:'+CAT_TOKEN(t)[1]+'"><div class="nm" title="'+t+'">'+t+'</div>'+
    '<div class="tr"><i style="width:'+(n/max*100)+'%"></i></div><div class="v">'+n+'</div></div>').join('')+'</div>';

  const filas = D.tokens.map((t,i)=>{
    const [cat, col] = CAT_TOKEN(t[0]);
    return [i+1, {html:'<span class="pill" style="--c:'+col+'">'+esc(t[0])+'</span>'}, t[1], cat, t[2]];
  });

  const porLinea = {};
  D.tokens.forEach(t=> (porLinea[t[2]] = porLinea[t[2]] || []).push(t));
  const cinta = '<div class="tape">'+Object.keys(porLinea).map(n=>
    '<div class="row"><i>'+n+'</i><div class="tk">'+porLinea[n].map(t=>{
      const [cat,col] = CAT_TOKEN(t[0]);
      let lex = t[1]; if(/^'.*'$/.test(lex) && t[0]!=='CADENA') lex = lex.slice(1,-1);
      if(t[0]==='CADENA') lex = '"'+lex.slice(1,-1)+'"';
      return '<span class="tok" style="--c:'+col+'"><b>'+esc(lex)+'</b><small>'+esc(t[0])+'</small></span>';
    }).join('')+'</div></div>').join('')+'</div>';

  let aviso = '';
  if(D.etapa===0 && D.mensajes.length)
    aviso = win({c:'pink', t:'errores_léxicos', body:D.mensajes.map(m=>msg(m,'err')).join('')});

  const leyenda = ['reservada','identificador','número','texto','operador','delimitador'].map(c=>{
    const col = {reservada:'var(--pink)',identificador:'var(--sky)','número':'var(--peach)',texto:'var(--mint)',operador:'var(--lilac)',delimitador:'var(--cream)'}[c];
    return '<span class="pill" style="--c:'+col+'">'+c+' · '+(cats[c]||0)+'</span>';
  }).join(' ');

  return '<div class="stack">'+aviso+
    stats([stat('TOKENS', fmt(D.tokens.length), 'reconocidos por PLY Lex','sky'),
           stat('TIPOS DISTINTOS', orden.length, 'de '+D.n_tipos+' definidos en el lexer','pink'),
           stat('LÍNEAS', D.lineas, 'del programa fuente','butter'),
           stat('IDENTIFICADORES', cats['identificador']||0, 'apariciones de variables','mint')])+
    win({c:'lilac', t:'cinta_de_tokens', meta:'<span class="tag">el programa tal como lo ve el lexer</span>', flush:true,
         body:'<div style="padding:16px 24px 0;display:flex;gap:8px;flex-wrap:wrap">'+leyenda+'</div>'+cinta})+
    '<div class="g-wide">'+
      win({c:'sky', t:'tabla_de_tokens', meta:'<span class="tag">'+D.tokens.length+' filas</span>', flush:true,
           body:tabla(['#','TIPO','LEXEMA','CATEGORÍA','LÍNEA'], filas, {idx:true, max:560})})+
      win({c:'butter', t:'frecuencia_por_tipo', body:barras})+
    '</div></div>';
};

/* ------------------------------------------------------- SINTÁCTICO */
V.sintactico = () => {
  if(!D || D.etapa < 2) {
    if(D && D.etapa===1 && D.fallo)
      return '<div class="stack">'+verdict(false,'ANÁLISIS SINTÁCTICO','EL PROGRAMA NO RESPETA LA GRAMÁTICA', esc(D.fallo))+
        win({c:'pink', t:'errores_de_sintaxis', body:D.mensajes.map(m=>msg(m,'err')).join('')})+'</div>';
    return bloqueado('sintactico');
  }
  let prof = 0, hojas = 0, sent = 0;
  (function medir(n, p){ prof = Math.max(prof,p); if(!n.h.length) hojas++; if(n.c==='stmt'||(n.c==='ctrl'&&['SI','MIENTRAS'].includes(n.t))) sent++; n.h.forEach(x=>medir(x,p+1)); })(D.ast, 1);

  const nodo = n => '<li><div class="nd '+n.c+'"><b>'+esc(n.t)+'</b>'+(n.d?'<span>'+esc(n.d)+'</span>':'')+'</div>'+
    (n.h.length ? '<ul>'+n.h.map(nodo).join('')+'</ul>' : '')+'</li>';
  const diagrama = '<div class="tree-box"><div class="tree" id="arbol" style="zoom:'+zoomArbol+'"><ul>'+nodo(D.ast)+'</ul></div></div>';

  const clase = {prog:'var(--ink);color:var(--butter)',stmt:'var(--butter)',ctrl:'var(--pink)',op:'var(--lilac)',hoja:'var(--mint)'};
  let esq = '';
  (function rec(n, pre, ultimo, raiz){
    const guia = raiz ? '' : pre + (ultimo ? '└── ' : '├── ');
    esq += '<div class="r"><span class="g">'+guia+'</span><span class="p" style="background:'+clase[n.c]+'">'+esc(n.t)+'</span>'+(n.d?'<span>'+esc(n.d)+'</span>':'')+'</div>';
    n.h.forEach((x,i)=> rec(x, raiz ? '' : pre + (ultimo ? '    ' : '│   '), i===n.h.length-1, false));
  })(D.ast, '', true, true);

  const leyenda = '<div style="display:flex;gap:8px;flex-wrap:wrap;padding:14px 24px;border-bottom:2px dashed var(--cream)">'+
    '<span class="pill" style="--c:var(--butter)">instrucción</span><span class="pill" style="--c:var(--pink)">control</span>'+
    '<span class="pill" style="--c:var(--lilac)">operación</span><span class="pill" style="--c:var(--mint)">hoja</span>'+
    '<span style="flex:1"></span><span class="zoom"><button class="btn sm" data-zoom="-1">−</button><button class="btn sm" data-zoom="0">ajustar</button><button class="btn sm" data-zoom="1">+</button></span></div>';

  return '<div class="stack">'+
    stats([stat('NODOS', D.nodos, 'en el árbol de sintaxis','sky'),
           stat('PROFUNDIDAD', prof, 'niveles desde la raíz','pink'),
           stat('HOJAS', hojas, 'variables, números y textos','mint'),
           stat('PRODUCCIONES', D.producciones, 'reglas de la gramática','lilac')])+
    winTabs({id:'ast', c:'sky', t:'árbol_de_sintaxis_abstracta', flush:true, items:[
      ['diagrama','Diagrama', leyenda+diagrama],
      ['esquema','Esquema', '<div class="outline">'+esq+'</div>']]})+
    '</div>';
};

/* -------------------------------------------------------- SEMÁNTICO */
V.semantico = () => {
  if(!D || D.etapa < 2) return bloqueado('semantico');
  const nE = D.errores.length, nA = D.advertencias.length;
  const golpes = {};
  D.errores.concat(D.advertencias).forEach(t=>{ const m = t.match(/^\[([EA]\d+)\]/); if(m) golpes[m[1]] = (golpes[m[1]]||0)+1; });

  const v = nE
    ? verdict(false,'ETAPA 1 · RESULTADO','SE ENCONTRARON '+nE+' ERRORES SEMÁNTICOS','La compilación se detiene aquí: no se genera representación intermedia, optimización ni bytecode hasta corregirlos.')
    : verdict(true,'ETAPA 1 · RESULTADO','EL PROGRAMA ES SEMÁNTICAMENTE CORRECTO', 'Tipos, variables y condiciones son coherentes'+(nA?', aunque hay '+nA+' advertencia'+(nA>1?'s':'')+' que no impiden continuar.':'. La compilación continúa hacia la representación intermedia.'));

  const diag = (nE||nA)
    ? D.errores.map(e=>msg(e,'err')).join('')+D.advertencias.map(a=>msg(a,'adv')).join('')
    : '<div class="note">Ningún error ni advertencia. 🎉</div>';

  const filas = D.tabla.map(s=>[{html:'<b>'+esc(s.nombre)+'</b>'}, {html:'<span class="pill" style="--c:var(--'+({entero:'peach',decimal:'butter',texto:'mint',logico:'lilac'}[s.tipo]||'cream2')+')">'+esc(s.tipo)+'</span>'}, s.linea, s.lecturas, s.valor]);
  const tablaSim = D.tabla.length ? tabla(['NOMBRE','TIPO','LÍNEA','LECTURAS','VALOR CONOCIDO'], filas)
    : '<div style="padding:22px" class="note">El programa no declaró ningún identificador.</div>';

  const cat = catalogo.length ? '<div class="catalog">'+catalogo.map(([c,dsc])=>{
    const n = golpes[c]||0;
    return '<div class="cat'+(n?' hit':'')+(c[0]==='A'?' a':'')+'"><span class="cd">'+c+'</span><span>'+esc(dsc)+'</span>'+
           (n?'<span class="ht">×'+n+'</span>':'<span></span>')+'</div>';
  }).join('')+'</div>' : '<div class="note">No se encontró el catálogo en el compilador.</div>';

  return '<div class="stack">'+v+
    stats([stat('ERRORES', nE, nE?'detienen la compilación':'ninguno', nE?'pink':'mint'),
           stat('ADVERTENCIAS', nA, 'no detienen la compilación','butter'),
           stat('SÍMBOLOS', D.tabla.length, 'en la tabla de símbolos','sky'),
           stat('CÓDIGOS ACTIVADOS', Object.keys(golpes).length, 'de '+catalogo.length+' del catálogo','lilac')])+
    '<div class="g2">'+
      win({c:'sky', t:'tabla_de_símbolos', meta:'<span class="tag">'+D.tabla.length+' identificadores</span>', flush:true, body:tablaSim})+
      win({c: nE?'pink':'butter', t:'diagnósticos', meta:'<span class="tag bad">'+nE+' E</span><span class="tag warn">'+nA+' A</span>', body:diag})+
    '</div>'+
    win({c:'lilac', t:'catálogo_de_errores_y_advertencias', meta:'<span class="tag">resaltados: los que aparecieron</span>', body:cat})+
    '</div>';
};

/* ------------------------------------------------------- INTERMEDIA */
V.intermedia = () => {
  if(!D || D.etapa < 4) return bloqueado('intermedia');
  const Q = D.cuadruplas;
  const temps = new Set(Q.map(c=>c.dest).filter(x=>/^t\d+$/.test(x))).size;
  const etiq = Q.filter(c=>c.op==='label').length;
  const esSalto = op => op==='if'||op==='ifFalse'||op==='goto';
  const saltos = Q.filter(c=>esSalto(c.op)).length;
  const filas = Q.map((c,i)=>[i+1, {html:'<span class="pill" style="--c:var(--'+(c.op==='label'?'pink':esSalto(c.op)?'lilac':c.op==='print'?'mint':'butter')+')">'+esc(c.op)+'</span>'}, c.a1, c.a2, {html:'<b>'+esc(c.dest)+'</b>'}]);
  return '<div class="stack">'+
    stats([stat('CUÁDRUPLAS', Q.length, 'instrucciones de tres direcciones','lilac'),
           stat('TEMPORALES', temps, 't1, t2, … para resultados parciales','sky'),
           stat('ETIQUETAS', etiq, 'destinos de salto L1, L2, …','pink'),
           stat('SALTOS', saltos, 'ifFalse … goto y goto','butter')])+
    '<div class="g2">'+
      win({c:'lilac', t:'tac_original.ir', meta:'<span class="tag">'+Q.length+' líneas</span>', flush:true, body:codeBlock(Q.map(c=>c.texto),'tac',{max:600})})+
      win({c:'sky', t:'cuádruplas', meta:'<span class="tag">(op, arg1, arg2, destino)</span>', flush:true,
           body:tabla(['#','OPERADOR','ARG 1','ARG 2','DESTINO'], filas, {idx:true, max:600})})+
    '</div>'+
    win({c:'butter', t:'cómo_leerlo', body:
      '<div class="note">Cada línea del <b>código de tres direcciones</b> tiene a lo sumo un operador y tres direcciones: dos operandos y un destino. Las expresiones largas se parten usando <b>temporales</b> (t1, t2…).</div>'+
      '<div class="note">Las estructuras <b>SI</b> y <b>MIENTRAS</b> desaparecen: se convierten en <b>etiquetas</b> y <b>saltos</b> : <b>ifFalse … goto</b> salta cuando la condición es falsa, así la rama verdadera queda justo debajo sin etiqueta propia, y <b>goto</b> salta siempre. La tabla de la derecha muestra exactamente las mismas instrucciones, guardadas como cuádruplas.</div>'})+
    '</div>';
};

/* ----------------------------------------------------- OPTIMIZACIÓN */
V.optimizacion = () => {
  if(!D || D.etapa < 5) return bloqueado('optimizacion');
  const T = D.tecnicas;
  const max = Math.max(1, ...Object.values(T));
  const usadas = Object.values(T).filter(v=>v>0).length;
  const total = Object.values(T).reduce((a,b)=>a+b,0);

  const tecnicas = Object.entries(NOMBRE_TEC).map(([k,n])=>{
    const v = T[k]||0, obl = OBLIGATORIAS.includes(k);
    return '<div class="tech'+(obl?' obl':'')+(v?'':' zero')+'"><span class="cd">'+k+'</span>'+
      '<span class="nm">'+n+'<small>'+(obl?'● obligatoria '+LETRA_TEC[k]+' del enunciado':'○ adicional')+'</small></span>'+
      '<span class="tr"><i style="width:'+(v/max*100)+'%"></i></span><span class="v">'+v+'</span></div>';
  }).join('');

  const fases = '<div class="steps">'+D.fases.map((f,i)=>{
    const act = f.antes!==f.despues;
    return '<div class="step'+(act?' act':'')+'"><span class="no">'+(i+1)+'</span><span class="nm">'+esc(f.nombre)+'</span>'+
      '<span class="ct">'+(act ? f.antes+' → '+f.despues : 'sin cambios')+'</span></div>';
  }).join('')+'</div>';

  let porFase = '';
  if(D.fases.length && D.fases.every(f=>f.codigo)){
    const items = D.fases.map((f,i)=>{
      const previo = i===0 ? D.cuadruplas.map(c=>c.texto) : D.fases[i-1].codigo;
      const {del, add} = diferencias(previo, f.codigo);
      const marcas = {}; add.forEach(j=> marcas[j]='add');
      let cuerpo = '<div style="padding:14px 20px;border-bottom:2px dashed var(--cream);display:flex;gap:10px;flex-wrap:wrap;align-items:center">'+
        '<b style="font-size:14px">'+esc(f.nombre)+'</b><span style="flex:1"></span>'+
        '<span class="tag ok">+ '+add.size+' nuevas o cambiadas</span><span class="tag bad">− '+del.size+' retiradas</span></div>';
      if(!add.size && !del.size) cuerpo += '<div style="padding:22px" class="note">Esta fase revisó el código y no encontró nada que cambiar.</div>';
      else {
        cuerpo += '<div class="g2" style="gap:0">'+
          '<div style="border-right:2px dashed var(--cream)"><div style="padding:10px 20px;font-family:var(--mono);font-size:11px;font-weight:700;color:var(--muted)">ANTES · '+previo.length+'</div>'+
            codeBlock(previo,'tac',{max:440, marcas:Object.fromEntries([...del].map(j=>[j,'del']))})+'</div>'+
          '<div><div style="padding:10px 20px;font-family:var(--mono);font-size:11px;font-weight:700;color:var(--muted)">DESPUÉS · '+f.codigo.length+'</div>'+
            codeBlock(f.codigo,'tac',{max:440, marcas})+'</div></div>';
      }
      return ['f'+i, 'Fase '+(i+1), cuerpo];
    });
    porFase = winTabs({id:'fases', c:'mint', t:'código_fase_por_fase', flush:true, items});
  }

  return '<div class="stack">'+
    stats([stat('ANTES', D.cuadruplas.length, 'cuádruplas originales','lilac'),
           stat('DESPUÉS', D.optimizadas.length, 'cuádruplas optimizadas','mint'),
           stat('TÉCNICAS USADAS', usadas+' / 9', OBLIGATORIAS.filter(k=>T[k]).length+' de 5 obligatorias','butter'),
           stat('APLICACIONES', total, 'veces que se aplicó una técnica','pink')])+
    '<div class="g2">'+
      win({c:'lilac', t:'técnicas', meta:'<span class="tag">● obligatoria  ○ adicional</span>', body:tecnicas})+
      win({c:'sky', t:'fases_en_orden', meta:'<span class="tag">en orden de ejecución</span>', body:fases})+
    '</div>'+porFase+
    win({c:'butter', t:'tac_optimizado.ir', meta:'<span class="tag dark">'+D.cuadruplas.length+' → '+D.optimizadas.length+'</span>', flush:true,
         body:codeBlock(D.optimizadas.map(c=>c.texto),'tac',{max:560})})+
    '</div>';
};

/* ------------------------------------------------------ COMPARACIÓN */
V.comparacion = () => {
  if(!D || D.etapa < 5) return bloqueado('comparacion');
  const o = D.comp;
  const orig = D.cuadruplas.map(c=>c.texto), opt = D.optimizadas.map(c=>c.texto);
  const {del, add} = diferencias(orig, opt);
  const mO = {}, mP = {};
  del.forEach(i=> mO[i]='del'); add.forEach(i=> mP[i]='add');

  const so = D.salidas_originales || [], sp = D.salidas[1] || [];
  const igual = D.etapa>=7 && JSON.stringify(so)===JSON.stringify(sp);

  return '<div class="stack">'+
    '<div class="g2 stretch">'+
      win({c:'mint', t:'porcentaje_de_reducción', body:
        '<div class="gauge-n">'+o.porcentaje.toFixed(2)+'%</div>'+
        '<div class="gauge"><i style="width:'+Math.min(100,Math.max(1.5,o.porcentaje))+'%"></i></div>'+
        '<div class="formula">((originales − optimizadas) / originales) × 100<br>= (('+o.originales+' − '+o.optimizadas+') / '+o.originales+') × 100 = <b>'+o.porcentaje.toFixed(2)+' %</b></div>'})+
      win({c:'butter', t:'conteo_de_instrucciones', body:
        '<div class="kv">'+
          '<div class="r">Cuádruplas originales<b>'+o.originales+'</b></div>'+
          '<div class="r">Cuádruplas optimizadas<b>'+o.optimizadas+'</b></div>'+
          '<div class="r">Instrucciones eliminadas<b style="background:var(--pink-s)">'+o.eliminadas+'</b></div>'+
          '<div class="r">Operaciones simplificadas<b style="background:var(--lilac-s)">'+o.simplificadas+'</b></div>'+
        '</div><div class="note" style="margin-top:12px">Simplificadas = plegado (O2) + identidades algebraicas (O3) + saltos con condición constante (O4).</div>'})+
    '</div>'+
    '<div class="g2">'+
      win({c:'lilac', t:'original.ir', meta:'<span class="tag">'+orig.length+'</span><span class="tag bad">− '+del.size+'</span>', flush:true, body:codeBlock(orig,'tac',{max:620, marcas:mO})})+
      win({c:'mint', t:'optimizado.ir', meta:'<span class="tag">'+opt.length+'</span><span class="tag ok">+ '+add.size+'</span>', flush:true, body:codeBlock(opt,'tac',{max:620, marcas:mP})})+
    '</div>'+
    (D.etapa>=7 ? verdict(igual,'MISMO RESULTADO OBSERVABLE', igual?'LA OPTIMIZACIÓN CONSERVÓ EL COMPORTAMIENTO':'LAS DOS VERSIONES NO COINCIDEN',
       'Ambas listas de cuádruplas se ejecutaron en la misma máquina. Original → <b>'+esc(JSON.stringify(so))+'</b> · Optimizada → <b>'+esc(JSON.stringify(sp))+'</b>') : '')+
    '</div>';
};

/* --------------------------------------------------------- BYTECODE */
V.bytecode = () => {
  if(!D || D.etapa < 6) return bloqueado('bytecode');
  const dis = D.desensamblado.split('\n');
  return '<div class="stack">'+
    win({c:'lilac', cls:'lil-bg', t:'restricción_del_enunciado', body:
      '<div style="display:flex;gap:22px;align-items:flex-start;flex-wrap:wrap">'+
        '<div style="flex:1;min-width:280px"><div class="kicker" style="background:var(--butter)">ÚNICA ENTRADA</div>'+
        '<h3 style="font-family:var(--pixel);font-size:22px;line-height:1.2">LAS '+D.optimizadas.length+' CUÁDRUPLAS OPTIMIZADAS</h3>'+
        '<p class="note" style="margin-top:10px">El generador no recibe el AST ni las cuádruplas originales. Como desde ahí no se ve la estructura del programa, reconstruye el flujo partiendo las cuádruplas en <b>bloques básicos</b> y convierte cada salto en un cambio de bloque.</p></div>'+
        '<div class="chipset" style="align-self:center"><span class="chip on">'+D.optimizadas.length+' cuádruplas</span><span class="chip">→</span><span class="chip">'+D.lineas_py+' líneas Python</span><span class="chip">→</span><span class="chip on" style="background:var(--mint)">'+D.n_instrucciones+' instrucciones</span></div>'+
      '</div>'})+
    stats([stat('BLOQUES BÁSICOS', D.bloques, 'ramas del despachador','lilac'),
           stat('LÍNEAS PYTHON', D.lineas_py, 'código generado','sky'),
           stat('INSTRUCCIONES', D.n_instrucciones, 'de la máquina de pila','mint'),
           stat('PYTHON', D.version_py, 'versión que compiló','butter')])+
    '<div class="g2">'+
      win({c:'sky', t:'generado.py', meta:'<span class="tag">compile(mode="exec")</span>', flush:true, body:codeBlock(D.codigo_py.split('\n'),'py',{max:640})})+
      win({c:'butter', t:'dis.dis(objeto)', meta:'<span class="tag">'+D.n_instrucciones+' instr.</span>', flush:true, body:codeBlock(dis,'dis',{max:640})})+
    '</div>'+
    win({c:'mint', t:'de_tres_direcciones_a_pila', body:
      '<div class="note">En el TAC los resultados parciales se guardan en <b>temporales</b>: <code style="font-family:var(--mono)">t1 = a + b</code>. La máquina virtual de Python trabaja con una <b>pila</b>: <code style="font-family:var(--mono)">LOAD_NAME a · LOAD_NAME b · BINARY_OP + · STORE_NAME t1</code>. Por eso en el bytecode los temporales dejan de ser registros: la pila cumple su papel.</div>'})+
    '</div>';
};

/* -------------------------------------------------------- EJECUCIÓN */
function memoriaComparada(){
  const opt = Object.fromEntries(D.memoria);
  const orig = D.memoria_original && D.memoria_original.length ? D.memoria_original : D.memoria;
  const nombres = orig.map(m=>m[0]).concat(D.memoria.map(m=>m[0]).filter(n=>!orig.some(m=>m[0]===n)));
  if(!nombres.length) return '<div style="padding:22px" class="note">Sin variables.</div>';
  const o = Object.fromEntries(orig);
  const quitadas = nombres.filter(n=>!(n in opt)).length;
  return tabla(['VARIABLE','CUÁDRUPLAS ORIGINALES','CUÁDRUPLAS OPTIMIZADAS'], nombres.map(n=>[
      {html:'<b>'+esc(n)+'</b>'}, n in o ? o[n] : '—',
      n in opt ? opt[n] : {html:'<span class="pill" style="--c:var(--pink-s)">eliminada</span>'}]))+
    (quitadas ? '<div class="note" style="padding:14px 18px;border-top:2px dashed var(--cream)">'+quitadas+' variable'+(quitadas>1?'s':'')+
      ' no llega'+(quitadas>1?'n':'')+' a la memoria optimizada: su valor nunca se imprime ni influye en lo que se imprime, así que la eliminación de código muerto (D · O7) quitó su asignación.</div>' : '');
}

V.ejecucion = () => {
  if(!D || D.etapa < 7) return bloqueado('ejecucion');
  const ok = D.coinciden;
  const nom = [['1 · árbol','sky','Intérprete que recorre el AST directamente.'],
               ['2 · cuádruplas','lilac','Máquina de cuádruplas optimizadas, con contador de programa.'],
               ['3 · bytecode','butter','exec() del objeto de código Python.']];
  const cajas = D.salidas.map((s,i)=> win({c:nom[i][1], t:nom[i][0], meta:'<span class="tag">'+s.length+' líneas</span>', body:
    '<div class="note" style="margin-bottom:14px">'+nom[i][2]+'</div>'+
    (s.length ? '<div class="outs">'+s.map((x,j)=>'<div class="out-line"><i>'+(j+1)+'</i>'+esc(x)+'</div>').join('')+'</div>' : '<div class="empty-out">(sin salida)</div>')})).join('');

  return '<div class="stack">'+
    verdict(ok,'VEREDICTO FINAL', ok?'LAS TRES EJECUCIONES COINCIDEN':'LAS TRES EJECUCIONES NO COINCIDEN',
      'El árbol, las cuádruplas optimizadas y el bytecode salen del mismo programa, así que deben imprimir lo mismo. Esa coincidencia comprueba que las traducciones y la optimización son correctas.')+
    '<div class="g3">'+cajas+'</div>'+
    '<div class="g-wide">'+
      win({c:'mint', t:'memoria_final', meta:'<span class="tag">sin temporales</span>', flush:true, body:memoriaComparada()})+
      win({c:'pink', t:'resumen_del_viaje', body:
        '<div class="kv">'+
          '<div class="r">Tokens<b>'+D.tokens.length+'</b></div>'+
          '<div class="r">Nodos del AST<b>'+D.nodos+'</b></div>'+
          '<div class="r">Cuádruplas<b>'+D.cuadruplas.length+' → '+D.optimizadas.length+'</b></div>'+
          '<div class="r">Instrucciones bytecode<b>'+D.n_instrucciones+'</b></div>'+
          '<div class="r">Tiempo total<b>'+D.ms.toFixed(1)+' ms</b></div></div>'})+
    '</div></div>';
};

/* ===================================================================
   NAVEGACIÓN
   =================================================================== */
function cabecera(s){
  const i = S.indexOf(s);
  const prev = S[i-1], next = S[i+1];
  const color = GRUPOS[s.g].c;
  const tiempo = D ? D.ms.toFixed(1)+' ms' : '— ms';
  return '<div class="ftabs">'+
      (prev ? '<button class="ftab nav" data-go="'+prev.k+'">‹ '+prev.t.toLowerCase()+'</button>' : '')+
      '<span class="ftab cur" style="background:var(--'+color+')">'+s.k+'.etapa <span class="x">●</span></span>'+
      (next ? '<button class="ftab nav" data-go="'+next.k+'">'+next.t.toLowerCase()+' ›</button>' : '')+
    '</div>'+
    '<section class="win hero c-'+color+'" style="margin-bottom:var(--gap)">'+
      '<div class="bar"><div class="dots"><i></i><i></i><i></i></div><span class="ttl">'+s.no+' · '+s.t.toLowerCase()+'</span>'+
      '<div class="meta"><span class="tag">PLY · LALR(1)</span><span class="tag dark">'+tiempo+'</span></div></div>'+
      '<div class="body"><div><span class="kicker">'+s.kick+'</span><h2>'+s.h+'<span class="cursor"></span></h2><p class="lead">'+s.d+'</p></div>'+
      '<div class="side-meta">'+(D && s.k!=='fuente' ? '<span class="tag">'+esc(nombrePrograma())+'</span>' : '')+'</div></div>'+
      spark('var(--'+(color==='pink'?'butter':'pink')+')','right:18px;top:58px')+
      spark('var(--mint)','right:58px;top:84px;width:20px;height:20px')+
    '</section>';
}

function pie(s){
  const i = S.indexOf(s);
  const prev = S[i-1], next = S[i+1];
  return '<div class="pager" style="margin-top:var(--gap)">'+
    (prev ? '<button class="btn" data-go="'+prev.k+'"><span><small>← anterior</small>'+prev.t+'</span></button>' : '<span></span>')+
    (next ? '<button class="btn y next" data-go="'+next.k+'"><span><small>siguiente →</small>'+next.t+'</span></button>' : '<span></span>')+
    '</div>';
}

function ir(k){
  recogerFuente();
  if(!sec(k)) return;
  const cambio = k!==seccion;
  seccion = k;
  const s = sec(k);
  $('#main').innerHTML = cabecera(s) + V[k]() + pie(s);
  pintarNav();
  if(k==='fuente') prepararEditor();
  centrarArbol();
  if(cambio) window.scrollTo({top:0, behavior:'instant'});
  try{ localStorage.setItem('seccion', k); }catch(e){}
}

function centrarArbol(){
  const b = document.querySelector('.tree-box');
  if(b) b.scrollLeft = Math.max(0, (b.scrollWidth - b.clientWidth)/2);
}

document.addEventListener('click', e=>{
  const go = e.target.closest('[data-go]');
  if(go){ ir(go.dataset.go); return; }
  const tb = e.target.closest('[data-tab]');
  if(tb){
    const box = tb.closest('[data-tabs]');
    tabState[box.dataset.tabs] = tb.dataset.tab;
    box.querySelectorAll('[data-tab]').forEach(b=> b.classList.toggle('on', b===tb));
    box.querySelectorAll('[data-pane]').forEach(p=> p.classList.toggle('on', p.dataset.pane===tb.dataset.tab));
    centrarArbol();
    return;
  }
  const z = e.target.closest('[data-zoom]');
  if(z){
    const d = +z.dataset.zoom;
    zoomArbol = d===0 ? .9 : Math.min(1.6, Math.max(.4, +(zoomArbol + d*.15).toFixed(2)));
    const a = $('#arbol'); if(a) a.style.zoom = zoomArbol;
    centrarArbol();
    return;
  }
  const ab = e.target.closest('[data-abrir]');
  if(ab){
    ponerCaso(Object.keys(casos)[+ab.dataset.abrir]);
    seccion = 'resumen';
    compilar();
    return;
  }
  const c = e.target.closest('[data-caso]');
  if(c){
    ponerCaso(Object.keys(casos)[+c.dataset.caso]);
    compilar();
  }
});

/* ===================================================================
   EDITOR
   =================================================================== */
function lineasMarcadas(){
  const m = {};
  if(!D || D.fuente!==fuente) return m;
  const ver = (t, cl) => { const r = String(t).match(/l[ií]nea\s+(\d+)/i); if(r && m[r[1]]!=='e') m[r[1]] = cl; };
  D.advertencias.forEach(t=>ver(t,'w'));
  D.mensajes.forEach(t=>ver(t,'e'));
  D.errores.forEach(t=>ver(t,'e'));
  return m;
}

function prepararEditor(){
  const ta = $('#ta'), pre = $('#hl'), gut = $('#gut');
  ta.value = fuente;
  const pintar = ()=>{
    fuente = ta.value;
    recordar();
    const lineas = fuente.split('\n');
    pre.innerHTML = lineas.map(l=>hl(l,'src')).join('\n')+'\n ';
    const marcas = lineasMarcadas();
    gut.innerHTML = lineas.map((_,i)=>'<div'+(marcas[i+1]?' class="'+marcas[i+1]+'"':'')+'>'+(i+1)+'</div>').join('')+'<div>&nbsp;</div>';
    $('#edInfo').textContent = lineas.length+' líneas · '+fuente.length+' caracteres'+(D && D.fuente!==fuente ? ' · sin compilar' : '');
    sync();
  };
  const sync = ()=>{ pre.scrollTop = ta.scrollTop; pre.scrollLeft = ta.scrollLeft; gut.scrollTop = ta.scrollTop; };
  ta.addEventListener('input', pintar);
  ta.addEventListener('scroll', sync);
  ta.addEventListener('keydown', e=>{
    if(e.key==='Tab'){
      e.preventDefault();
      const i = ta.selectionStart;
      ta.value = ta.value.slice(0,i)+'    '+ta.value.slice(ta.selectionEnd);
      ta.selectionStart = ta.selectionEnd = i+4; pintar();
    }
  });
  pintar();
  $('#btnSave').onclick = descargar;
  $('#btnReset').onclick = ()=>{ reemplazar(base); compilar(); };
  $('#btnOpen').onclick = ()=> $('#fileIn').click();
  $('#fileIn').onchange = e=>{ abrirArchivo(e.target.files[0]); e.target.value = ''; };
  const volver = $('#btnVolver');
  if(volver) volver.onclick = ()=>{
    ({fuente, base, archivo, casoActual} = respaldo);
    respaldo = null; aviso = null;
    ponerFuente(fuente); compilar();
  };
}

/* Cambia el programa del editor. Si el que habia tenia cambios propios, se
   guarda aparte para poder recuperarlo. */
function reemplazar(texto){
  recogerFuente();
  respaldo = fuente!==base && fuente!==texto ? {fuente, base, archivo, casoActual} : null;
  aviso = null;
  ponerFuente(texto);
}
function ponerCaso(nombre){
  reemplazar(casos[nombre]);
  casoActual = nombre; archivo = ''; base = casos[nombre];
  recordar();
}

const TAMANO_MAXIMO = 200 * 1024;
async function abrirArchivo(f){
  if(!f) return;
  const rechazar = texto=>{ aviso = {texto, tipo:'err'}; ir('fuente'); };
  if(f.size > TAMANO_MAXIMO) return rechazar('«'+f.name+'» pesa más de 200 KB. Elige un programa más pequeño.');
  let texto;
  try{
    const datos = await f.arrayBuffer();
    // El Bloc de notas puede guardar en ANSI, por eso hay un segundo intento.
    try{ texto = new TextDecoder('utf-8',{fatal:true}).decode(datos); }
    catch(e){ texto = new TextDecoder('windows-1252').decode(datos); }
  }catch(e){ return rechazar('No se pudo leer «'+f.name+'».'); }
  if(/[\u0000-\u0008\u000e-\u001f]/.test(texto)) return rechazar('«'+f.name+'» no es un archivo de texto. Abre un .nota o un .txt.');
  if(!texto.trim()) return rechazar('«'+f.name+'» está vacío.');
  texto = texto.replace(/\r\n?/g,'\n');
  reemplazar(texto);
  archivo = f.name; casoActual = ''; base = texto;
  aviso = {texto:'Se abrió «'+f.name+'».', tipo:'inf'};
  recordar();
  seccion = 'fuente';
  await compilar();
}

/* El programa se guarda en el navegador, asi no se pierde al recargar. */
function recordar(){
  try{ localStorage.setItem('programa', JSON.stringify({fuente, base, archivo, casoActual})); }catch(e){}
}
function recuperar(){
  try{
    const g = JSON.parse(localStorage.getItem('programa'));
    if(!g || typeof g.fuente!=='string' || typeof g.base!=='string') return;
    fuente = g.fuente; base = g.base;
    archivo = String(g.archivo||'');
    casoActual = casos[g.casoActual] ? g.casoActual : '';
  }catch(e){}
}

function recogerFuente(){ const ta = document.getElementById('ta'); if(ta) fuente = ta.value; }
function ponerFuente(txt){
  fuente = txt;
  const ta = document.getElementById('ta');
  if(ta){ ta.value = txt; ta.dispatchEvent(new Event('input')); }
}
function descargar(){
  recogerFuente();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([fuente],{type:'text/plain'}));
  a.download = archivo ? archivo.replace(/\.[^.]*$/,'')+'.nota' : 'programa.nota';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href), 1000);
}

/* ===================================================================
   COMPILAR
   =================================================================== */
async function compilar(){
  recogerFuente();
  const e = $('#estado');
  e.textContent = 'compilando…'; e.className = 'run';
  try{
    const res = await fetch('/api/compilar', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({fuente})});
    D = await res.json();
  }catch(err){
    e.textContent = 'sin conexión con el servidor'; e.className = 'err';
    return;
  }
  if(D.errores.length){ e.textContent = D.errores.length+(D.errores.length>1?' errores semánticos':' error semántico'); e.className = 'err'; }
  else if(D.fallo){ e.textContent = D.etapa<1 ? 'error léxico' : D.etapa<2 ? 'error de sintaxis' : 'no compila'; e.className = 'err'; }
  else { e.textContent = 'compilado · '+D.ms.toFixed(1)+' ms'; e.className = 'ok'; }
  ir(seccion);
}

/* ===================================================================
   ARRANQUE
   =================================================================== */
async function iniciar(){
  armarNav();
  const [rc, rk, rd] = await Promise.all([fetch('/api/casos'), fetch('/api/catalogo'), fetch('/api/descripciones')]);
  casos = await rc.json();
  catalogo = await rk.json();
  DESC = await rd.json();
  casoActual = Object.keys(casos)[0];
  fuente = base = casos[casoActual];
  recuperar();
  try{ const g = localStorage.getItem('seccion'); if(g && sec(g)) seccion = g; }catch(e){}
  await compilar();
}

document.addEventListener('keydown', e=>{
  if(e.key==='F5' || (e.ctrlKey && e.key==='Enter')){ e.preventDefault(); compilar(); }
  if(e.ctrlKey && !e.shiftKey && !e.altKey && e.key.toLowerCase()==='o'){
    e.preventDefault();
    if(seccion!=='fuente') ir('fuente');
    $('#fileIn').click();
  }
});

/* Soltar un archivo en cualquier parte de la pagina. Sin esto el navegador
   abriria el archivo y se perderia la interfaz. */
const traeArchivo = e => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
const marcarSoltar = si => { const w = $('#winEditor'); if(w) w.classList.toggle('soltar', si); };
document.addEventListener('dragover', e=>{ if(traeArchivo(e)){ e.preventDefault(); marcarSoltar(true); } });
document.addEventListener('dragleave', e=>{ if(!e.relatedTarget) marcarSoltar(false); });
document.addEventListener('drop', e=>{
  if(!traeArchivo(e)) return;
  e.preventDefault(); marcarSoltar(false);
  abrirArchivo(e.dataTransfer.files[0]);
});
$('#btnRun').onclick = compilar;
iniciar();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# SERVIDOR LOCAL
# ---------------------------------------------------------------------------

class Manejador(BaseHTTPRequestHandler):

    def log_message(self, *args):
        pass

    def _responder(self, cuerpo, tipo='application/json; charset=utf-8',
                   codigo=200):
        datos = cuerpo.encode('utf-8')
        self.send_response(codigo)
        self.send_header('Content-Type', tipo)
        self.send_header('Content-Length', str(len(datos)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        if self.path.startswith('/favicon'):
            self.send_response(204)
            self.end_headers()
            return
        # Compilar solo se pide con POST; por GET, como cualquier otra
        # direccion, devuelve la pagina.
        respuesta = None
        if not self.path.startswith('/api/compilar'):
            respuesta = respuesta_api(self.path)
        if respuesta is None:
            self._responder(PAGINA, 'text/html; charset=utf-8')
        else:
            self._responder(respuesta)

    def do_POST(self):
        if not self.path.startswith('/api/compilar'):
            self._responder('{}', codigo=404)
            return
        largo = int(self.headers.get('Content-Length', 0))
        self._responder(respuesta_api(self.path,
                                      self.rfile.read(largo).decode('utf-8')))


def puerto_libre(desde=7800):
    for numero in range(desde, desde + 40):
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', numero)) != 0:
                return numero
    return 0


def main():
    if C is None:
        print('No se encontro el compilador.')
        print('Coloca Compilador_Final.py en la misma carpeta que este '
              'archivo y vuelve a ejecutar.')
        input('\nPresiona Enter para cerrar...')
        return

    puerto = puerto_libre()
    direccion = 'http://127.0.0.1:%d' % puerto
    servidor = ThreadingHTTPServer(('127.0.0.1', puerto), Manejador)

    print('-' * 62)
    print('  MINI COMPILADOR DE NOTAS  -  interfaz web  -  2do parcial')
    print('-' * 62)
    print('  Interfaz abierta en   %s' % direccion)
    print('  Para cerrarla, vuelve aqui y presiona Ctrl + C')
    print('-' * 62)

    if '--sin-navegador' not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(direccion)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print('\n  Interfaz cerrada.')
        servidor.shutdown()


if __name__ == '__main__':
    main()
