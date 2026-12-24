# MiniCompilador ⚙️

[![pruebas](https://github.com/imnotfab15/minicompilador/actions/workflows/pruebas.yml/badge.svg)](https://github.com/imnotfab15/minicompilador/actions/workflows/pruebas.yml)

**Un compilador para un lenguaje propio, en español, que muestra todo lo que pasa por dentro:** desde que lee la primera palabra hasta que el programa se ejecuta como bytecode de Python.

🌐 **Versión web:** [imnotfab15.github.io/minicompilador](https://imnotfab15.github.io/minicompilador/). Corre en el navegador, sin instalar nada.

![Panel general de la interfaz, con una tarjeta por cada etapa del compilador](imagenes/resumen.webp)

```text
INICIO
    promedio = (15 + 14 + 16 + 17) / 4;
    SI (promedio >= 11) {
        imprimir("APROBADO");
    } SINO {
        imprimir("DESAPROBADO");
    }
FIN
```

| 9 optimizaciones | 12 errores y 5 advertencias | 3 formas de ejecutar | 26 pruebas |
|---|---|---|---|
| hasta 87.5 % menos instrucciones en los casos incluidos | con código y número de línea | que deben dar el mismo resultado | una compara 3000 programas al azar |

## 👀 Qué vas a encontrar

El recorrido tiene cuatro partes: **escribir**, **analizar**, **traducir** y **comprobar**.

1. [✍️ Editor](#%EF%B8%8F-1-editor)
2. [🔍 Análisis](#-2-análisis)
3. [🔁 Traducción y optimización](#-3-traducción-y-optimización)
4. [✅ Ejecución y pruebas](#-4-ejecución-y-pruebas)

---

### ✍️ 1. Editor

Escribe un programa, elige uno de los 10 casos o abre un archivo `.nota` o `.txt`. También puedes arrastrarlo. Lo que escribes se guarda en el navegador, así que no se pierde al recargar.

![Editor con un programa y los botones para abrir, restaurar y guardar](imagenes/fuente.webp)

---

### 🔍 2. Análisis

#### 2.1 Léxico: del texto a las piezas

El programa se separa en tokens: palabras reservadas, nombres, números, textos y símbolos.

![Cinta de tokens, con un color por categoría](imagenes/lexico.webp)

#### 2.2 Sintáctico: de las piezas al árbol

Los tokens se agrupan según la gramática y forman un árbol que se puede explorar.

![Árbol de sintaxis abstracta del programa](imagenes/sintactico.webp)

#### 2.3 Semántico: ¿tiene sentido?

Revisa tipos, variables sin valor, divisiones entre cero y bucles que no terminan. Muestra todos los errores juntos, sin ejecutar el programa.

![Tabla de símbolos y lista de errores de un programa con fallas a propósito](imagenes/semantico.webp)

---

### 🔁 3. Traducción y optimización

#### 3.1 Código intermedio

El árbol se convierte en cuádruplas: instrucciones simples, con una sola operación cada una.

![Código de tres direcciones y su tabla de cuádruplas](imagenes/intermedia.webp)

#### 3.2 Optimización, fase por fase

Seis fases quitan lo que sobra. Lo eliminado aparece en rojo y lo nuevo, en verde.

![Código antes y después de la primera fase de optimización](imagenes/optimizacion.webp)

#### 3.3 Antes y después

En el programa del enunciado, 23 cuádruplas quedan en 8 y el resultado es el mismo.

![Comparación del código original y el optimizado, con 65.22 % de reducción](imagenes/comparacion.webp)

#### 3.4 Bytecode de Python

Las cuádruplas optimizadas se traducen a Python y se compilan para su máquina virtual.

![Código Python generado y su bytecode desensamblado](imagenes/bytecode.webp)

---

### ✅ 4. Ejecución y pruebas

#### 4.1 Un programa, tres caminos

Cada programa se ejecuta desde el árbol, desde las cuádruplas y desde el bytecode. Si algún resultado no coincide, la interfaz lo avisa.

![Los tres caminos de ejecución dan el mismo resultado](imagenes/ejecucion.webp)

#### 4.2 Todos los casos

Los 10 programas de prueba, compilados de una vez. En conjunto, pasan de 143 a 91 cuádruplas.

![Cuádruplas originales y optimizadas de cada caso](imagenes/pruebas.webp)

---

## 💻 Ejecutarlo

En la [versión web](https://imnotfab15.github.io/minicompilador/) no hace falta instalar nada. La primera vez el navegador descarga Python (unos 5 MB) y después compila ahí mismo: el programa no se envía a ningún servidor.

Para usarlo en tu computadora necesitas Python 3.13.

```bash
git clone https://github.com/imnotfab15/minicompilador.git
cd minicompilador
pip install -r requirements.txt
python Interfaz.py
```

La interfaz se abre sola en el navegador. En [`ejemplos/`](ejemplos) hay dos programas para probar, uno correcto y otro con errores.

| Para | Comando |
|---|---|
| Ver los 10 casos en la terminal | `python -X utf8 Compilador_Final.py` |
| Correr las pruebas | `python -m unittest discover pruebas` |
| Armar la versión web en `_sitio/` | `python web/construir.py` |

## 📝 El lenguaje

| Elemento | Cómo se escribe |
|---|---|
| Programa | `INICIO` … `FIN` |
| Asignación | `nota = 15.5;` |
| Decisión | `SI (nota >= 11) { … } SINO { … }` |
| Repetición | `MIENTRAS (i < 5) { … }` |
| Mostrar | `imprimir("Hola");` |
| Operadores | `+` `-` `*` `/` `==` `!=` `>` `>=` `<` `<=` |
| Comentario | `// así` |

## 📁 Archivos

| Archivo | Contenido |
|---|---|
| [Compilador_Final.py](Compilador_Final.py) | Todas las etapas del compilador |
| [Interfaz.py](Interfaz.py) | La interfaz y el servidor que la sirve en tu computadora |
| [web/](web) | La versión web: corre Interfaz.py en el navegador con Pyodide |
| [pruebas/](pruebas) | Las pruebas automáticas |
| [Informe técnico](docs/informe-tecnico.pdf) | 90 páginas con el diseño, el código y la evidencia |
| [Diapositivas](docs/diapositivas.pdf) | El proyecto en 23 diapositivas |

El informe y las diapositivas corresponden a la versión entregada en el curso. Después se corrigieron errores, y se agregaron la apertura de archivos, el guardado automático, las pruebas y la versión web. Por eso los números de línea ya no coinciden.

## 💛 Créditos

Proyecto integrador del curso Compiladores, Facultad de Ingeniería de Sistemas, Universidad Nacional San Luis Gonzaga (Ica, Perú), 2026.

**Fabiana Pineda Kú** · [@imnotfab15](https://github.com/imnotfab15)

El análisis léxico y sintáctico usa [PLY](https://github.com/dabeaz/ply), y la versión web corre con [Pyodide](https://pyodide.org).
