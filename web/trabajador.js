/* MiniCompilador en el navegador: el hilo que corre Python.

   Carga Pyodide (Python 3.13 compilado para el navegador) y PLY, copia
   Compilador_Final.py e Interfaz.py a su memoria y responde las direcciones
   /api/ con la misma funcion que usa el servidor local: respuesta_api().
   Corre aparte de la pagina, asi esta no se congela mientras compila. */
'use strict';

const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.29.5/full/';
const CARPETA = '/home/pyodide/minicompilador';
const ARCHIVOS = ['Compilador_Final.py', 'Interfaz.py'];

const avisar = (paso, estado) => postMessage({tipo: 'paso', paso, estado});
const texto = (error) => String((error && error.message) || error);

async function leer(nombre) {
  const respuesta = await fetch('py/' + nombre);
  if (!respuesta.ok) {
    throw new Error('no se pudo leer ' + nombre + ' (' + respuesta.status + ')');
  }
  return respuesta.text();
}

const preparado = (async () => {
  avisar('python', 'run');
  importScripts(PYODIDE + 'pyodide.js');
  const pyodide = await loadPyodide({
    indexURL: PYODIDE,
    // PLY avisa por stderr cada vez que arma sus tablas; lo demas se muestra.
    stderr: (linea) => {
      if (linea !== 'Generating LALR tables') console.warn(linea);
    },
  });
  avisar('python', 'ok');

  avisar('ply', 'run');
  await pyodide.loadPackage('ply', {messageCallback: () => {}});
  avisar('ply', 'ok');

  avisar('compilador', 'run');
  const fuentes = await Promise.all(ARCHIVOS.map(leer));
  pyodide.FS.mkdirTree(CARPETA);
  ARCHIVOS.forEach((nombre, i) => {
    pyodide.FS.writeFile(CARPETA + '/' + nombre, fuentes[i]);
  });
  pyodide.runPython([
    'import os, sys',
    'os.chdir(' + JSON.stringify(CARPETA) + ')',
    'sys.path.insert(0, ' + JSON.stringify(CARPETA) + ')',
    'import Interfaz',
    'if Interfaz.C is None:',
    '    import Compilador_Final  # para ver el error real',
    '    raise RuntimeError("Interfaz.py no pudo cargar el compilador")',
  ].join('\n'));
  const responder = pyodide.pyimport('Interfaz').respuesta_api;
  avisar('compilador', 'ok');
  return responder;
})();

preparado.then(
  () => postMessage({tipo: 'listo'}),
  (error) => postMessage({tipo: 'fallo', mensaje: texto(error)}),
);

// Los mensajes se atienden en orden y de uno en uno, como el candado del
// servidor local: PLY guarda estado global.
onmessage = async ({data}) => {
  const {id, ruta, cuerpo} = data;
  try {
    const responder = await preparado;
    const json = responder(ruta, cuerpo || '');
    if (typeof json !== 'string') throw new Error('dirección desconocida: ' + ruta);
    postMessage({tipo: 'respuesta', id, json});
  } catch (error) {
    postMessage({tipo: 'respuesta', id, error: texto(error)});
  }
};
