/* MiniCompilador en el navegador: el puente entre la pagina y Python.

   La pagina es la misma de Interfaz.py y pide sus datos a direcciones /api/,
   igual que en tu computadora. En la web no hay servidor: este archivo atiende
   esas peticiones y se las pasa a trabajador.js, que corre Interfaz.py con
   Pyodide. Mientras Python carga, muestra un aviso con cada paso.

   Va al principio de <head>, antes que las fuentes y los estilos: asi Python
   empieza a descargarse apenas se abre la pagina. */
(() => {
  'use strict';

  const PASOS = [
    ['python', 'Python 3.13', 'Pyodide, unos 5 MB la primera vez'],
    ['ply', 'PLY 3.11', 'análisis léxico y sintáctico'],
    ['compilador', 'MiniCompilador', 'Compilador_Final.py e Interfaz.py'],
  ];
  const LEER = {off: 'en espera', run: 'cargando', ok: 'listo', bad: 'no cargó'};

  const fetchOriginal = window.fetch.bind(window);
  const pendientes = new Map();
  const pasos = {};
  let siguienteId = 1;
  let trabajador = null;
  let fallo = null;       // {mensaje, sinReintento} si Python no se pudo cargar
  let aviso = null;       // el aviso, una vez que la pagina existe
  let terminado = false;  // la pagina ya dibujo su primera vista

  /* ---------------------------------------------------------- TRABAJADOR */
  function marcar(clave, situacion) {
    pasos[clave] = situacion;
    // Marca de tiempo de cada paso, visible en las herramientas del navegador.
    if (performance.mark) performance.mark('minicompilador:' + clave + ':' + situacion);
    pintar();
  }

  function fallar(mensaje, sinReintento) {
    if (fallo) return;
    fallo = {mensaje: mensaje || 'error desconocido', sinReintento: !!sinReintento};
    for (const [clave, situacion] of Object.entries(pasos)) {
      if (situacion === 'run') pasos[clave] = 'bad';
    }
    // Las peticiones que ya esperaban se quedan esperando: el aviso explica
    // el problema y ofrece reintentar. Las nuevas fallan enseguida.
    pendientes.clear();
    pintar();
  }

  function arrancar() {
    if (typeof WebAssembly !== 'object' || typeof Worker !== 'function') {
      fallar('Este navegador no puede ejecutar Python. Prueba con una versión ' +
             'reciente de Chrome, Edge, Firefox o Safari.', true);
      return;
    }
    trabajador = new Worker('trabajador.js');
    trabajador.addEventListener('message', ({data}) => {
      if (data.tipo === 'paso') {
        marcar(data.paso, data.estado);
      } else if (data.tipo === 'fallo') {
        fallar(data.mensaje);
      } else if (data.tipo === 'respuesta') {
        const pedido = pendientes.get(data.id);
        if (!pedido) return;
        pendientes.delete(data.id);
        if ('error' in data) pedido.rechazar(new Error(data.error));
        else pedido.resolver(data.json);
      }
    });
    trabajador.addEventListener('error', (evento) => {
      evento.preventDefault();
      fallar(evento.message || 'el compilador no arrancó');
    });
  }

  /* ------------------------------------------------- PETICIONES A /api/ */
  window.fetch = function (recurso, opciones) {
    const url = typeof recurso === 'string' ? recurso : String((recurso && recurso.url) || recurso);
    if (!url.startsWith('/api/')) return fetchOriginal(recurso, opciones);
    return new Promise((resolver, rechazar) => {
      if (fallo) {
        rechazar(new Error(fallo.mensaje));
        return;
      }
      const id = siguienteId++;
      pendientes.set(id, {resolver, rechazar});
      const cuerpo = opciones && typeof opciones.body === 'string' ? opciones.body : '';
      trabajador.postMessage({id, ruta: url, cuerpo});
    }).then((json) => new Response(json, {
      headers: {'Content-Type': 'application/json; charset=utf-8'},
    }));
  };

  /* ------------------------------------------------------ AVISO DE CARGA */
  function montar() {
    const app = document.querySelector('.app');
    const main = document.getElementById('main');
    let espera = null;

    aviso = document.createElement('div');
    aviso.className = 'carga';
    aviso.hidden = true;
    aviso.innerHTML =
      '<section class="win c-butter" role="dialog" aria-modal="true" aria-labelledby="cargaTitulo" aria-describedby="cargaTexto">' +
        '<div class="bar"><div class="dots"><i></i><i></i><i></i></div><span class="ttl">preparando_compilador</span></div>' +
        '<div class="body">' +
          '<span class="kicker">EN TU NAVEGADOR</span>' +
          '<h2 id="cargaTitulo">CARGANDO PYTHON<span class="cursor"></span></h2>' +
          '<p class="lead" id="cargaTexto">El compilador está escrito en Python. Tu navegador lo descarga y lo ejecuta aquí mismo: lo que escribas no sale de tu equipo.</p>' +
          '<ol class="pasos" aria-live="polite">' +
            PASOS.map(([clave, nombre, detalle]) =>
              '<li class="off" data-paso="' + clave + '"><span class="bx" aria-hidden="true"></span>' +
              '<span><b>' + nombre + '</b><small>' + detalle + '</small></span>' +
              '<span class="sr"> · ' + LEER.off + '</span></li>').join('') +
          '</ol>' +
          '<div class="fallo" hidden><p></p><button class="btn y" type="button">Reintentar</button></div>' +
        '</div>' +
      '</section>';
    document.body.appendChild(aviso);
    aviso.querySelector('.fallo button').addEventListener('click', () => location.reload());

    const cerrar = () => {
      terminado = true;
      clearTimeout(espera);
      aviso.hidden = true;
      if (app) app.removeAttribute('inert');
    };

    // La pagina no responde hasta que Python cargue. El aviso aparece solo si
    // la carga tarda, para no parpadear cuando el navegador ya tiene Python.
    if (main && main.firstElementChild && !fallo) {
      cerrar();
    } else {
      if (app) app.setAttribute('inert', '');
      espera = setTimeout(() => { if (!terminado) aviso.hidden = false; }, 300);
      // En cuanto la pagina dibuja su primera vista, el aviso sobra.
      if (main) {
        new MutationObserver((cambios, observador) => {
          if (!main.firstElementChild || fallo) return;
          observador.disconnect();
          cerrar();
        }).observe(main, {childList: true});
      }
    }
    pintar();
  }

  function pintar() {
    if (!aviso) return;
    for (const [clave] of PASOS) {
      const situacion = pasos[clave] || 'off';
      const li = aviso.querySelector('[data-paso="' + clave + '"]');
      li.className = situacion;
      li.querySelector('.bx').textContent = situacion === 'ok' ? '✓' : situacion === 'bad' ? '✕' : '';
      li.querySelector('.sr').textContent = ' · ' + LEER[situacion];
    }
    const estado = document.getElementById('estado');
    if (fallo) {
      const caja = aviso.querySelector('.fallo');
      const boton = caja.querySelector('button');
      const primeraVez = caja.hidden;
      aviso.querySelector('h2').textContent = 'NO SE PUDO CARGAR PYTHON';
      aviso.querySelector('.lead').textContent = fallo.sinReintento
        ? fallo.mensaje
        : 'Revisa tu conexión a internet y vuelve a intentarlo.';
      caja.querySelector('p').textContent = fallo.sinReintento ? '' : 'Detalle: ' + fallo.mensaje;
      boton.hidden = fallo.sinReintento;
      caja.hidden = false;
      aviso.hidden = false;
      if (primeraVez && !fallo.sinReintento) boton.focus();
      if (estado) {
        estado.textContent = 'Python no cargó';
        estado.className = 'err';
      }
    } else if (!terminado && estado) {
      estado.textContent = 'cargando Python…';
      estado.className = 'run';
    }
  }

  arrancar();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', montar, {once: true});
  } else {
    montar();
  }
})();
