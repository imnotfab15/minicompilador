"""Arma la version web del MiniCompilador.

La pagina es la misma que sirve Interfaz.py en tu computadora. Solo cambia
quien responde sus peticiones /api/: en la web no hay servidor, asi que
web/puente.js se las pasa a web/trabajador.js, que corre Interfaz.py en el
navegador con Pyodide.

    python web/construir.py            # deja el sitio en _sitio/
    python web/construir.py otra/ruta  # o en la carpeta que le digas

Para verlo: python -m http.server --directory _sitio
"""

import ast
import shutil
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
WEB = RAIZ / 'web'
ARCHIVOS_WEB = ['puente.js', 'puente.css', 'trabajador.js', 'favicon.svg']
ARCHIVOS_PY = ['Compilador_Final.py', 'Interfaz.py']

CABECERA = '''<meta name="description" content="Compilador de un lenguaje propio en español que muestra cada etapa por dentro, de la primera palabra al bytecode. Corre en el navegador.">
<meta name="theme-color" content="#F7EFDF">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
<link rel="stylesheet" href="puente.css">
'''

# Cada cambio debe aparecer las veces indicadas. Si Interfaz.py cambia y uno
# deja de calzar, la construccion se detiene en vez de publicar una pagina a
# medias.
CAMBIOS = [
    # El puente va primero: antes que el codigo de la pagina, para que este
    # ya encuentre atendidas sus direcciones /api/, y antes que las fuentes,
    # para que Python empiece a descargarse sin esperarlas.
    ('<meta charset="utf-8">\n',
     '<meta charset="utf-8">\n<script src="puente.js"></script>\n', 1),
    ('</head>', CABECERA + '</head>', 1),
    # imnotfab15.github.io lo comparten varios proyectos y el navegador
    # guarda los datos por dominio: las claves llevan el nombre de este.
    ("localStorage.getItem('programa')",
     "localStorage.getItem('minicompilador.programa')", 1),
    ("localStorage.setItem('programa',",
     "localStorage.setItem('minicompilador.programa',", 1),
    ("localStorage.getItem('seccion')",
     "localStorage.getItem('minicompilador.seccion')", 1),
    ("localStorage.setItem('seccion',",
     "localStorage.setItem('minicompilador.seccion',", 1),
    # Aqui no hay servidor con el cual perder la conexion.
    ("'sin conexión con el servidor'", "'no se pudo compilar'", 1),
]


def pagina_de_interfaz():
    """El texto de PAGINA, leido sin ejecutar Interfaz.py: asi no hace falta
    tener PLY instalado para construir el sitio."""
    arbol = ast.parse((RAIZ / 'Interfaz.py').read_text(encoding='utf-8'))
    for nodo in arbol.body:
        if (isinstance(nodo, ast.Assign) and len(nodo.targets) == 1
                and getattr(nodo.targets[0], 'id', None) == 'PAGINA'):
            return ast.literal_eval(nodo.value)
    raise SystemExit('No se encontró PAGINA en Interfaz.py.')


def pagina_web():
    pagina = pagina_de_interfaz()
    for viejo, nuevo, veces in CAMBIOS:
        encontradas = pagina.count(viejo)
        if encontradas != veces:
            raise SystemExit('Se esperaba %d vez %r en la página de '
                             'Interfaz.py y aparece %d.'
                             % (veces, viejo, encontradas))
        pagina = pagina.replace(viejo, nuevo)
    return pagina


def construir(destino):
    destino = Path(destino)
    pagina = pagina_web()
    if destino.exists():
        # Solo borra un sitio que este mismo archivo armo antes.
        armado = (destino / 'index.html').is_file() and \
            (destino / 'py' / 'Interfaz.py').is_file()
        if any(destino.iterdir()) and not armado:
            raise SystemExit('%s ya existe y no es un sitio armado antes; '
                             'elige otra carpeta.' % destino)
        shutil.rmtree(destino)
    (destino / 'py').mkdir(parents=True)
    (destino / 'index.html').write_text(pagina, encoding='utf-8', newline='\n')
    for nombre in ARCHIVOS_WEB:
        shutil.copyfile(WEB / nombre, destino / nombre)
    for nombre in ARCHIVOS_PY:
        shutil.copyfile(RAIZ / nombre, destino / 'py' / nombre)
    return destino


if __name__ == '__main__':
    sitio = construir(sys.argv[1] if len(sys.argv) > 1 else RAIZ / '_sitio')
    print('Sitio listo en', sitio)
