// El asistente del panel (docs/agente.md): un botón flotante que abre una conversación con el modelo. Las respuestas
// llegan en flujo (NDJSON, `flujo` de api.js) y se pintan por partes; lo que escribe en la base espera la aprobación de
// la persona en una tarjeta; las acciones que pide el servidor (navegar, recargar, insignias, mapa, presentacion,
// recorrido, automatica) se validan aquí antes de hacerse. El plan guiado de la presentación (el recorrido narrado)
// tiene su tarjeta y su barra fija, y la presentación automática su franja (agente-recorrido.js). Las preguntas se
// escriben o se dicen: el micrófono del cuadro de escribir las transcribe (dictado.js). Y las respuestas se pueden oír:
// con «Leer las respuestas en voz alta» encendido (o si la pregunta llegó por voz), el turno pide `contexto.voz` y el
// servidor manda, mientras el modelo escribe, las frases firmadas que el locutor (locutor.js) dice en orden con la voz
// de la ventana (voz-panel.js: la voz clonada de Mnemo, con la del navegador de respaldo). Con la respuesta inmediata
// (docs/agente.md, «La respuesta inmediata»), cada pregunta recibe primero una o dos frases con la idea general, que se
// pintan arriba de la respuesta del turno («Respuesta inmediata · preparando el detalle…») y se dicen antes que ella;
// un plan que llega mientras suena espera a que termine. Con una presentación abierta en esta ventana (o un proyector
// que maneja esta pestaña) y su «Voz» encendida, la sala oye: aunque «Leer las respuestas» esté apagado, el turno pide
// `contexto.voz_adelanto` y se dice solo la inmediata (con la voz clonada si lee las respuestas; si no, con la del
// navegador); la respuesta sigue escrita. Vive en document.body, fuera de #raiz y de #vista: sobrevive a cada cambio
// de vista.
//
// Dos ayudas para no perderse: la bienvenida dice qué tiene a la vista el asistente (la sección abierta, la ficha o la
// reunión, y cuántos filtros) y pone primero las sugerencias que van con esa sección; y en una pantalla ancha (1360 px
// o más) el botón «Fijar al lado» deja el panel como una columna a la derecha, sin tapar la vista (la preferencia
// dura lo que la pestaña, con lo demás de GUARDADO). En la presentación y en el proyector sigue flotando: allí la
// vista ya le hace sitio.
//
// Fotos adjuntas (docs/agente.md, «Planillas físicas por foto»): si el estado trae `adjuntos` (el rol está en
// `agente_planillas.roles` y hay modelo), el cuadro de escribir ofrece la cámara (input con capture="environment") y
// la galería (con `multiple`), como mucho `max_por_mensaje` fotos: una planilla o cualquier otra imagen. Cada foto se
// prepara en el navegador, de a una (la memoria de un celular económico no da para varias de 12 MP a la vez): se reduce
// a `lado_max`, se vuelve a codificar como JPEG (sin EXIF ni GPS) con `calidad`, bajándola si pasa de `max_bytes`, se
// avisa si es pequeña, oscura o movida, se puede girar, y su miniatura se dibuja en un canvas (nunca con `.src =`). Se
// sube cruda a POST /api/planillas/fotos (la bandeja del panel, que empieza a leerla de fondo: la describe y, si es una
// hoja que lista personas, transcribe sus filas) y el mensaje lleva sus ids en `adjuntos`. El modelo de la
// conversación nunca recibe la imagen: le llega lo que el panel leyó, enmascarado (`leer_planilla`), y lo que dice de
// cada foto mientras la lee (la etiqueta y el resumen de esa herramienta) lo escribe el servidor.
// «Reintentar» y «Nueva conversación» conservan las fotos (en memoria, nunca en el almacenamiento del navegador). Los
// gráficos de la analítica (acción `grafico`, y la parte `grafico` de una herramienta al repintar) los dibuja
// agente-graficos.js.
//
// Seguridad: nada de lo que escribe el modelo se pinta como HTML. Entra con textContent o como nodos de texto, y el
// Markdown se convierte a nodos con una lista cerrada de elementos (lo demás, también «<img …>», queda como texto). Los
// enlaces solo van a rutas del panel (las de RUTAS en app.js que el rol puede abrir) o, en otra pestaña, al origen https
// de Mnemo que da /api/agente/estado. Las plantillas `html` de este archivo solo llevan íconos de la tabla fija de ui.js.
import { api, ErrorApi, FLUJO_CORTADO, flujo, hayCambiosSinGuardar, registrarPendiente, sesion } from './api.js';
import { accionesMapa, estadoMapa, mapaListo } from './agente-mapa.js';
import { accionesPresentacion, accionPresentacion, estadoPresentacion, presentacionLista, proyectorVivo, recorridoEnCurso }
  from './agente-presentacion.js';
// Lo que el puente puede no tener todavía (`pedirPantalla`), por el espacio de nombres: un import con nombre que no
// existe rompería la carga del módulo entero
import * as puente from './agente-presentacion.js';
import { automaticaValida, crearFranjaAutomatica, crearTarjetaRecorrido, montarBarraRecorrido, pausaPorMensaje,
  pausaPorVoz, recorridoDelChat, tarjetaDe, tarjetaValida } from './agente-recorrido.js';
import { sinBase, url } from './base.js';
import { crearDictado, soporteDeDictado, textoDeEstado } from './dictado.js';
import { crearLocutor } from './locutor.js';
import { confirmar as preguntar, esMovil, fecha, html, icono, montar, num } from './ui.js';
import { fijarInfoVoz, tomarVoz, vozDelEstado } from './voz-panel.js';

// El validador de la acción `presentacion` (forma estricta, op en lista blanca, capítulo como id, paso de 1 a 60 y una
// explicación que se ve tal cual): vive en el puente, que también valida lo que llega por el canal del proyector
export { accionPresentacion };

const GUARDADO = 'yj_agente';             // sessionStorage: {abierto, conversacion, uid, hablar, lado}; se borra en olvidar() de app.js
const ANCHO_LADO = '(min-width: 1360px)'; // desde aquí cabe el panel al lado sin apretar la vista
// Cómo se llama cada sección del menú (las claves `nav` de app.js) cuando la bienvenida dice qué tiene a la vista
const NOMBRES_VISTA = { panel: 'el Panel', mapa: 'el Mapa 3D', personas: 'Habitantes', trabajo: 'Mi trabajo',
  reuniones: 'Reuniones', calidad: 'Calidad de datos', importar: 'Importar y exportar', usuarios: 'Usuarios',
  ajustes: 'Ajustes', cuenta: 'Mi cuenta', presentacion: 'la Presentación' };
// Las secciones que pueden traer sugerencias propias (`sugerencias_vista` del estado): las del menú, y la ficha o la
// reunión abierta
const SECCIONES = new Set([...Object.keys(NOMBRES_VISTA), 'ficha', 'reunion']);
const MAX_SUGERENCIAS = 6;
// Qué sugerencias del rol van primero en cada sección: las que hablan de lo que esa sección muestra. Solo cambia el
// orden: las frases son las que manda el servidor para el rol
const AFINES = { panel: /prioriz|indicador/i, mapa: /mapa|barrios|veredas/i, personas: /persona por su nombre/i,
  trabajo: /trabajo|cola|llam/i, reuniones: /reuni/i, calidad: /duplicad|conflicto/i, importar: /planilla/i,
  presentacion: /propuesta|pres[eé]nt/i, usuarios: /equipo|usuario/i };
const MAX_TEXTO = 4000;                   // el tope de MensajeIn.texto en la API
const VIGENCIA_ESTADO_MS = 5 * 60 * 1000; // el estado (disponible, tope de mensajes) se vuelve a pedir al cambiar de vista
const REINTENTO_ESTADO_MS = 30 * 1000;    // si no se pudo leer, no se insiste en cada vista
// El aviso de que el estado cambió: lo manda Ajustes (vistas/ajustes.js) al conectar o desconectar Mnemo y al guardar
// los ajustes del asistente, y el estado se vuelve a pedir en el acto (si no, valdría el de antes hasta 5 minutos)
const EVENTO_ESTADO = 'agente:estado';
const ESPERA_VOZ_MS = 75 * 1000;          // lo que se espera la transcripción de una pregunta por voz (el panel le da 60 s a Mnemo)
const AVISO_VOZ_MS = 8 * 1000;            // lo que se queda a la vista un error del micrófono
const ESTADOS = new Set(['inicio', 'ok', 'error', 'pendiente', 'aprobada', 'rechazada']);
// Errores del turno que no se arreglan repitiendo el mismo mensaje. Los de Mnemo como modelo: la conexión se cayó, el
// plan no incluye el chat o no quedan créditos; `proveedor`, la conversación es de un proveedor del modelo que ya no
// está. `mnemo_sin_modelo` (la cuenta no tiene un modelo disponible ahora, también si su proveedor se cayó un momento) y
// `llm_peticion` (el proveedor rechazó la petición, también por una sobrecarga a mitad de la respuesta) sí ofrecen
// «Reintentar»: pueden ser pasajeros
const SIN_REINTENTO = new Set(['volumen', 'borrada', 'sin_pendientes', 'permiso', 'larga', 'agente_apagado', 'sin_configurar',
  'no_existe', 'proveedor', 'mnemo_conexion', 'mnemo_plan', 'mnemo_creditos']);
// Errores tras los que esta conversación puede no servir: se ofrece «Nueva conversación» (con `llm_peticion`, además
// de «Reintentar»)
const CON_NUEVA = new Set(['larga', 'no_existe', 'borrada', 'proveedor', 'llm_peticion']);
// Errores tras los que pudo cambiar el estado del asistente (el rol apagado, sin proveedor del modelo, la conexión con
// Mnemo caída o sin permiso para usar sus modelos): se vuelve a leer, y al administrador se le explica qué hacer
const RELEER_ESTADO = new Set(['agente_apagado', 'sin_configurar', 'mnemo_conexion', 'mnemo_sin_modelo']);
// Las claves de la dirección que viajan al modelo como filtros de la vista: las que deja pasar el servidor
// (`CLAVES_FILTRO` de app/agente/sistema.py, que decide mande lo que mande el navegador): los filtros de Habitantes y
// el mapa que el asistente también puede usar y el estado de algunas vistas (orden y página del directorio, pestaña de
// Calidad, la persona de «Mi trabajo», el periodo de Usuarios). Ninguna otra: ni la lista de origen, el liderazgo o el
// régimen de salud, ni la selección o el dibujo del mapa (`ids`, `poligono`); tampoco lo que trae la vuelta de Mnemo a
// Ajustes en la dirección (`code`, `state` e `iss`, o `error`) ni una clave desconocida
const CLAVES_CONTEXTO = new Set(['q', 'zona', 'lugar_id', 'area_id', 'fuente', 'etiqueta', 'con_cedula', 'con_telefono',
  'precision', 'reunion_id', 'asistio', 'consentimiento', 'tratables', 'sexo', 'edad_min', 'edad_max', 'tipo_documento',
  'cedula_verificada', 'completitud_max', 'puesto_id', 'con_puesto', 'con_mesa', 'votacion_estado', 'donde', 'abordado',
  'contactado', 'abordaje_estado', 'ultimo_resultado', 'sin_acercamiento_dias', 'proximo_vencido', 'canal_autorizado',
  'situacion', 'requiere_actualizacion', 'varios_telefonos', 'telefono_estado', 'estado_civil', 'nivel_educativo',
  'situacion_laboral', 'tenencia_vivienda', 'estrato', 'mios', 'creado_por', 'actualizado_por', 'menor',
  'cambio_tipo', 'cambio_desde', 'cambio_hasta', 'cambio_por',
  ...['cedula', 'telefono', 'sexo', 'edad', 'lugar', 'puesto', 'mesa', 'direccion', 'puesto_mesa'].map((c) => `sin_${c}`),
  'ids_total', 'orden', 'pagina', 'p', 'uid', 'desde', 'hasta', 'por', 'agrupar']);
const MAX_FILTROS = 30;
// El encuadre del mapa en el contexto, como lo deja pasar el servidor (`sistema._mapa`): el centro solo de lejos (zoom
// de 14 o menos), con 2 decimales (unos 1,1 km), y el zoom con uno. De cerca, el centro de la pantalla puede ser el
// punto de una persona: al resaltar a una sola, el mapa se encuadra en ella
const MAPA_ZOOM_CENTRO = 14;
const MAPA_DECIMALES = 2;
const MAX_TEXTO_RONDA = 100000;           // `texto_ronda`: el texto final de una ronda (como en una conversación guardada)
const MAX_ADELANTO = 600;                 // la respuesta inmediata (el servidor la corta en 420 caracteres y un «…»)
// La tarjeta de aprobación muestra entero lo que se va a escribir: el servidor manda los valores enteros y no ofrece lo
// que no cabe en estos topes (`TARJETA_VALOR` y `TARJETA_FILAS` de app/agente/bucle.py; las etiquetas, de hasta 80).
// Aquí no se recorta nada: si llega algo que no se puede mostrar entero, la tarjeta no deja aprobar
const TARJETA_VALOR = 4000;
const TARJETA_FILAS = 40;
const TARJETA_ETIQUETA = 80;
// Por qué se cayó la conexión con Mnemo (`mnemo.conexion.motivo` del estado)
const CAIDA_MNEMO = {
  revocada: 'Mnemo ya no la acepta: se revocó en Mnemo, venció por no usarse o la cuenta se desactivó.',
  clave: 'Cambió la clave del administrador del panel y la conexión guardada ya no se puede leer.',
  alterada: 'Sus datos en la base del panel no coinciden con los que se guardaron cifrados (o se guardó con una versión anterior del panel): por seguridad, dejó de usarse.',
  error: 'Mnemo respondió algo inesperado al renovarla.',
};
// Las fotos adjuntas: la bandeja del panel (app/api/planillas.py). La subida lleva la foto tal cual como
// cuerpo (como el audio del dictado) y quitar una foto que no se llegó a mandar la borra de la bandeja (es de quien la
// subió)
const RUTA_FOTOS = '/api/planillas/fotos';
const rutaFoto = (id) => `/api/planillas/${encodeURIComponent(id)}`;
const ID_FOTO = /^[A-Za-z0-9_-]{1,64}$/;       // el id que da la bandeja (va en la ruta: nada más)
const ESPERA_FOTO_MS = 90 * 1000;             // una subida de ~1 MB con la señal del campo
const LADO_MIN_FOTO = 200;                    // el servidor no acepta un lado mayor más chico (tampoco se lee)
const LADO_AVISO_FOTO = 1600;                 // más chica, la letra de una planilla de 20 columnas no se distingue
const LADO_REVISION = 400;                    // la copia chica de la foto entera donde se mide la luz
// La nitidez se mide en un recorte del centro de RECORTE_NITIDEZ px, con la foto a LADO_NITIDEZ de lado mayor: la
// escala en la que el trazo de la letra de una planilla tiene 1 a 3 px (en la copia de 400 px una foto movida se ve
// nítida)
const LADO_NITIDEZ = 1200;
const RECORTE_NITIDEZ = 400;
const BRILLO_MIN = 70;                        // brillo medio (0–255) por debajo del cual la foto está oscura
// Varianza del laplaciano por debajo de la cual está movida o desenfocada: baja a propósito (solo lo muy borroso; un
// aviso de más cansa y se deja de leer)
const NITIDEZ_MIN = 40;
const CALIDAD_MIN = 0.5;                      // la calidad JPEG más baja que se prueba antes de achicar la foto
const MINIATURA = { ancho: 54, alto: 72 };    // la miniatura del cuadro de escribir, en píxeles CSS
// El aviso fijo junto a la cámara: qué se fotografía y qué no (Ley 1581: datos sensibles y biométricos). Las columnas
// políticas también se tapan: el lector no las transcribe (`lector_planillas.INSTRUCCIONES`), así que en la foto solo
// llegarían al proveedor del modelo, también con `agente_politicos` apagado
const AVISO_FOTOS = 'Solo planillas o listas. No fotografíe cédulas. Tape columnas de salud, etnia, víctima o '
  + 'políticas. Borre la foto del teléfono.';
// Lo que dice que esta persona ya no puede subir fotos (su rol, los ajustes o el compromiso vigente cambiaron): se
// vuelve a leer el estado y la cámara se oculta
const FOTOS_APAGADAS = new Set(['planillas_apagado', 'compromiso_fotos', 'permiso']);
const AVISOS_FOTO = {
  pequena: 'Foto pequeña: puede que la letra no se lea. Acérquese o use la cámara con más resolución.',
  oscura: 'Foto oscura: tómela con más luz.',
  movida: 'Foto movida o desenfocada: si las letras no se leen, tome otra.',
};

// ───────── Utilidades ─────────

/** Un texto de una fuente externa (el servidor, el modelo): solo cadenas, recortadas a `max`. */
const texto = (v, max = 4000) => (typeof v === 'string' ? v.slice(0, max) : '');
const entero = (v) => (Number.isInteger(v) && v >= 0 ? v : null);
const rutaActual = () => sinBase(location.pathname).replace(/\/+$/, '') || '/';

function el(etiqueta, clase, contenido) {
  const e = document.createElement(etiqueta);
  if (clase) e.className = clase;
  if (contenido != null) e.textContent = contenido;
  return e;
}

// Los íconos salen de la tabla fija de ui.js: se arman una vez y se clonan
const plantillas = new Map();
function ico(nombre) {
  let t = plantillas.get(nombre);
  if (!t) {
    t = document.createElement('template');
    t.innerHTML = String(html`${icono(nombre)}`);
    plantillas.set(nombre, t);
  }
  return t.content.firstElementChild.cloneNode(true);
}

let estilos = null;
// Como zona.js: la hoja se pide al montar y el botón aparece cuando cargó (sin un destello sin estilos)
function cargarEstilos() {
  estilos ||= new Promise((listo) => {
    const l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = new URL('../css/agente.css', import.meta.url).href;
    l.dataset.agente = '';
    l.onload = l.onerror = () => listo();
    document.head.append(l);
  });
  return estilos;
}

// ───────── Enlaces permitidos ─────────

/** Adónde puede llevar un enlace del asistente: `{tipo: 'interno', ruta}` (una ruta del panel que el rol abre, con su
 * consulta), `{tipo: 'mnemo', href}` (https del origen de Mnemo) o null (queda como texto). `rutaPanel(ruta)` es la
 * de app.js: `{nav, permitida}` o null. */
export function destinoEnlace(destino, { origenMnemo = null, rutaPanel = () => null,
  origen = globalThis.location?.origin } = {}) {
  if (typeof destino !== 'string' || !origen) return null;
  const d = destino.trim();
  // Sin espacios, controles ni barras invertidas: los navegadores «arreglan» esas direcciones de formas distintas
  if (!d || d.length > 2048 || /[\u0000- \u007f\\]/.test(d)) return null;
  let u;
  try { u = new URL(d, origen); } catch { return null; }
  if (u.username || u.password) return null;
  const interna = (d.startsWith('/') && !d.startsWith('//')) || /^https?:\/\//i.test(d);
  if (interna && u.origin === origen) {
    const ruta = sinBase(u.pathname).replace(/\/+$/, '') || '/';
    if (!rutaPanel(ruta)?.permitida || u.search.length > 600) return null;
    return { tipo: 'interno', ruta: ruta + u.search };
  }
  if (origenMnemo && u.protocol === 'https:' && u.origin === origenMnemo) return { tipo: 'mnemo', href: u.href };
  return null;
}

/** Los filtros de la vista que van en el contexto de cada mensaje: de `consulta` (un `location.search`), solo las
 * claves conocidas (CLAVES_CONTEXTO), la primera vez que aparece cada una, con el valor recortado a 200 caracteres y
 * como mucho 30. Nunca lo que trae la vuelta de Mnemo (`code`, `state`, `iss`, `error`, `error_description`). */
export function filtrosDe(consulta) {
  const filtros = {};
  let n = 0;
  for (const [k, v] of new URLSearchParams(typeof consulta === 'string' ? consulta : '')) {
    if (n >= MAX_FILTROS) break;
    if (CLAVES_CONTEXTO.has(k) && !Object.hasOwn(filtros, k)) { filtros[k] = v.slice(0, 200); n++; }
  }
  return filtros;
}

/** El encuadre del mapa que va en el contexto de cada mensaje, de `c` ({centro: [lon, lat] o {lat, lon|lng}, zoom}, lo
 * que da el mapa): el zoom con un decimal y, solo con el zoom de MAPA_ZOOM_CENTRO o menos, el centro redondeado a
 * MAPA_DECIMALES. Sin un zoom válido no va el centro (podría ser de cerca). null si no queda nada que mandar. */
export function encuadreMapa(c) {
  if (!c || typeof c !== 'object') return null;
  const centro = c.centro ?? c.center;
  let lon = null, lat = null;
  if (Array.isArray(centro) && centro.length === 2) [lon, lat] = centro;
  else if (centro && typeof centro === 'object') { lat = centro.lat; lon = centro.lon ?? centro.lng; }
  const ok = (v, min, max) => typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max;
  const r = (v, d) => Math.round(v * 10 ** d) / 10 ** d;
  if (!ok(c.zoom, 0, 24)) return null;
  const zoom = r(c.zoom, 1);
  if (zoom > MAPA_ZOOM_CENTRO || !ok(lon, -180, 180) || !ok(lat, -90, 90)) return { zoom };
  return { centro: [r(lon, MAPA_DECIMALES), r(lat, MAPA_DECIMALES)], zoom };
}

/** ¿Tiene `s` más de `max` caracteres? Contados como el servidor, por puntos de código (un emoji es uno). */
function pasaDe(s, max) {
  if (s.length <= max) return false;
  let n = 0;
  for (const _ of s) if (++n > max) return true;
  return false;
}

/** Las filas [etiqueta, valor] de una tarjeta de aprobación (`detalle` del evento `confirmar` o de lo pendiente al
 * abrir una conversación), todas y enteras, o null si no se pueden mostrar enteras: más de TARJETA_FILAS filas, un
 * valor de más de TARJETA_VALOR caracteres, una etiqueta de más de TARJETA_ETIQUETA o una fila que no es un par de
 * textos (el servidor manda siempre textos). Nunca se recorta ni se descarta una fila en silencio: lo que se aprueba es
 * lo que se ve. */
export function filasTarjeta(detalle) {
  if (detalle == null) return [];
  if (!Array.isArray(detalle) || detalle.length > TARJETA_FILAS) return null;
  const filas = [];
  for (const p of detalle) {
    if (!Array.isArray(p) || p.length !== 2) return null;
    const [k, v] = p;
    if (typeof k !== 'string' || typeof v !== 'string' || pasaDe(k, TARJETA_ETIQUETA) || pasaDe(v, TARJETA_VALOR)) {
      return null;
    }
    filas.push([k, v]);
  }
  return filas;
}

/** Por qué no se puede aprobar una tarjeta (el evento `confirmar` o lo pendiente al abrir una conversación), o null si
 * se puede: la guardó una versión anterior del panel (`vieja`, que pone el servidor: cortaba cada valor a 500
 * caracteres sin marcarlo, y el servidor tampoco la aprueba) o trae más de lo que puede mostrar entero
 * (filasTarjeta() da null). Rechazarla, sí. */
export function bloqueoTarjeta(ev) {
  if (ev?.vieja === true) {
    return 'No se puede aprobar: se preparó con una versión anterior del panel, que no mostraba los datos enteros. '
      + 'Rechácela y pídale al asistente que la vuelva a proponer.';
  }
  if (filasTarjeta(ev?.detalle) === null) {
    return 'No se puede aprobar: trae más de lo que la tarjeta puede mostrar entero. Rechácela y pídale al asistente '
      + 'que lo divida en partes o lo acorte.';
  }
  return null;
}

// ───────── Fotos adjuntas: lo que se calcula sin el navegador ─────────

/** Los topes de las fotos que da el estado (`adjuntos`: {max_por_mensaje, lado_max, calidad, max_bytes}), o null si
 * no llegan o no tienen la forma esperada: sin ellos la cámara no se ofrece. */
export function limitesFotos(a) {
  if (!a || typeof a !== 'object' || Array.isArray(a)) return null;
  const entre = (v, min, max) => Number.isInteger(v) && v >= min && v <= max;
  const { max_por_mensaje: max, lado_max: lado, calidad, max_bytes: bytes } = a;
  if (!entre(max, 1, 10) || !entre(lado, LADO_MIN_FOTO, 8000) || !entre(bytes, 50000, 20000000)) return null;
  if (typeof calidad !== 'number' || !Number.isFinite(calidad) || calidad < 0.3 || calidad > 1) return null;
  return { maxPorMensaje: max, ladoMax: lado, calidad, maxBytes: bytes };
}

/** El tamaño al que se reduce una foto de `ancho` × `alto` para que su lado mayor no pase de `ladoMax` (nunca se
 * agranda): {ancho, alto, escala}, en píxeles enteros de al menos 1. */
export function medidasFoto(ancho, alto, ladoMax) {
  const escala = Math.min(1, ladoMax / Math.max(ancho, alto, 1));
  return { ancho: Math.max(1, Math.round(ancho * escala)), alto: Math.max(1, Math.round(alto * escala)), escala };
}

/** Las calidades JPEG que se prueban, de la del estado hacia abajo de a 0,1 hasta CALIDAD_MIN: si con la más baja la
 * foto todavía pesa más de `max_bytes`, se achica. */
export function pasosCalidad(calidad) {
  const pasos = [];
  for (let q = calidad; q >= CALIDAD_MIN - 1e-9; q -= 0.1) pasos.push(Math.round(q * 100) / 100);
  return pasos.length ? pasos : [calidad];
}

/** La luz y la nitidez de una copia chica de la foto (`datos`: los píxeles RGBA de `ancho` × `alto`, como los da
 * getImageData): `brillo`, la luminancia media (0–255), y `nitidez`, la varianza del laplaciano de la luminancia (baja
 * en una foto movida o desenfocada: los bordes de la letra se borran). */
export function revisarLuz(datos, ancho, alto) {
  const n = ancho * alto;
  if (!n || !datos || datos.length < n * 4) return { brillo: 0, nitidez: 0 };
  const y = new Float32Array(n);
  let suma = 0;
  for (let i = 0; i < n; i++) {
    y[i] = 0.299 * datos[i * 4] + 0.587 * datos[i * 4 + 1] + 0.114 * datos[i * 4 + 2];
    suma += y[i];
  }
  let s = 0, s2 = 0, k = 0;
  for (let f = 1; f < alto - 1; f++) {
    for (let c = 1; c < ancho - 1; c++) {
      const i = f * ancho + c;
      const l = y[i - 1] + y[i + 1] + y[i - ancho] + y[i + ancho] - 4 * y[i];
      s += l;
      s2 += l * l;
      k++;
    }
  }
  const media = k ? s / k : 0;
  return { brillo: suma / n, nitidez: k ? s2 / k - media * media : 0 };
}

/** Qué avisar de una foto ya preparada: `pequena` (su lado mayor original no llega a LADO_AVISO_FOTO), `oscura` y
 * `movida`. Son avisos: la foto se puede mandar igual. Una foto oscura tiene poco contraste y por eso también poca
 * nitidez: se avisa solo lo primero (más luz lo arregla). */
export function avisosFoto({ ladoOriginal, brillo, nitidez }) {
  const avisos = [];
  if (ladoOriginal < LADO_AVISO_FOTO) avisos.push('pequena');
  if (brillo < BRILLO_MIN) avisos.push('oscura');
  else if (nitidez < NITIDEZ_MIN) avisos.push('movida');
  return avisos;
}

// ───────── Fotos adjuntas: prepararlas en el navegador ─────────
// Todo pasa por un canvas: la foto se abre con su orientación (EXIF), se dibuja al tamaño de subida y se vuelve a
// codificar como JPEG, así que no sale nada de lo que traía el archivo (EXIF, GPS, el modelo del teléfono). Los lienzos
// grandes se sueltan en cuanto dejan de servir (ancho 0) y la imagen abierta, con close(): una foto a la vez.

const errorFoto = (mensaje) => Object.assign(new Error(mensaje), { mensajeFoto: mensaje });

/** La imagen abierta (un archivo del selector o una foto ya preparada), derecha según su EXIF. */
async function abrirImagen(fuente) {
  try {
    return await createImageBitmap(fuente, { imageOrientation: 'from-image' });
  } catch {
    return createImageBitmap(fuente); // un navegador sin las opciones (también la endereza: es lo que hace por defecto)
  }
}

function lienzo(ancho, alto) {
  const c = document.createElement('canvas');
  c.width = ancho;
  c.height = alto;
  return c;
}

/** Dibuja `fuente` en todo `destino`, sobre blanco (un PNG transparente no queda negro en el JPEG). */
function pintarEn(destino, fuente, opciones) {
  const ctx = destino.getContext('2d', opciones);
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, destino.width, destino.height);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(fuente, 0, 0, destino.width, destino.height);
  return ctx;
}

/** La luz de `fuente` (en una copia entera de LADO_REVISION px) y su nitidez (en un recorte del centro, a la escala
 * de la letra). Si el navegador no deja leer los píxeles, no se avisa nada. */
function medirLuz(fuente) {
  const { width: w, height: h } = fuente;
  const m = medidasFoto(w, h, LADO_REVISION);
  const c = lienzo(m.ancho, m.alto);
  // El recorte: RECORTE_NITIDEZ px de la foto puesta a LADO_NITIDEZ (o lo que haya, si es más chica)
  const escala = Math.min(1, LADO_NITIDEZ / Math.max(w, h));
  const sw = Math.min(w, RECORTE_NITIDEZ / escala), sh = Math.min(h, RECORTE_NITIDEZ / escala);
  const r = lienzo(Math.max(1, Math.round(sw * escala)), Math.max(1, Math.round(sh * escala)));
  try {
    const ctx = pintarEn(c, fuente, { willReadFrequently: true });
    const { brillo } = revisarLuz(ctx.getImageData(0, 0, m.ancho, m.alto).data, m.ancho, m.alto);
    const cr = r.getContext('2d', { willReadFrequently: true });
    cr.fillStyle = '#fff';
    cr.fillRect(0, 0, r.width, r.height);
    cr.drawImage(fuente, (w - sw) / 2, (h - sh) / 2, sw, sh, 0, 0, r.width, r.height);
    const { nitidez } = revisarLuz(cr.getImageData(0, 0, r.width, r.height).data, r.width, r.height);
    return { brillo, nitidez };
  } catch {
    return { brillo: 255, nitidez: Infinity };
  } finally {
    c.width = c.height = 0;
    r.width = r.height = 0;
  }
}

/** La miniatura de la foto en su canvas (entera, centrada): lo único que se ve de ella en el chat. */
function dibujarMiniatura(mini, fuente) {
  const ctx = mini?.getContext('2d');
  if (!ctx) return;
  ctx.clearRect(0, 0, mini.width, mini.height);
  const e = Math.min(mini.width / fuente.width, mini.height / fuente.height);
  const w = fuente.width * e, h = fuente.height * e;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(fuente, (mini.width - w) / 2, (mini.height - h) / 2, w, h);
}

const aBlob = (c, calidad) => new Promise((listo) => c.toBlob(listo, 'image/jpeg', calidad));

/** El JPEG de `c` que cabe en `lim.maxBytes`: con la calidad del estado y, si pesa más, con calidades más bajas
 * (pasosCalidad); si ni con la más baja cabe, más chica (un 80 % por vuelta). {blob, ancho, alto}. `c` no se toca. */
async function codificar(c, lim) {
  let actual = c;
  try {
    for (;;) {
      for (const q of pasosCalidad(lim.calidad)) {
        const b = await aBlob(actual, q);
        if (b && b.type === 'image/jpeg' && b.size <= lim.maxBytes) {
          return { blob: b, ancho: actual.width, alto: actual.height };
        }
      }
      const m = medidasFoto(actual.width, actual.height, Math.floor(Math.max(actual.width, actual.height) * 0.8));
      if (Math.max(m.ancho, m.alto) < LADO_MIN_FOTO) {
        throw errorFoto('La foto pesa demasiado aun reducida: tómela de nuevo.');
      }
      const chico = lienzo(m.ancho, m.alto);
      pintarEn(chico, actual);
      if (actual !== c) actual.width = actual.height = 0;
      actual = chico;
    }
  } finally {
    if (actual !== c) actual.width = actual.height = 0;
  }
}

/** Prepara para subir la foto `archivo` con los topes `lim` (limitesFotos) y dibuja su miniatura en `mini`:
 * {blob, ancho, alto, avisos}. Falla con `mensajeFoto` si no es una imagen que el navegador abra o es demasiado
 * chica. */
async function prepararImagen(archivo, lim, mini) {
  let bmp;
  try {
    bmp = await abrirImagen(archivo);
  } catch {
    throw errorFoto('No se pudo abrir esa imagen: elija una foto (JPEG o PNG).');
  }
  let c = null;
  try {
    const ladoOriginal = Math.max(bmp.width, bmp.height);
    if (ladoOriginal < LADO_MIN_FOTO) throw errorFoto('La imagen es demasiado pequeña para leerla.');
    const luz = medirLuz(bmp);
    const m = medidasFoto(bmp.width, bmp.height, lim.ladoMax);
    c = lienzo(m.ancho, m.alto);
    pintarEn(c, bmp);
    bmp.close();    // la imagen entera ya no hace falta: se suelta antes de codificar
    dibujarMiniatura(mini, c);
    const r = await codificar(c, lim);
    return { ...r, avisos: avisosFoto({ ladoOriginal, ...luz }) };
  } finally {
    bmp.close();
    if (c) c.width = c.height = 0;
  }
}

/** La foto `blob` girada 90° a la derecha, con los mismos topes, y su miniatura nueva en `mini`:
 * {blob, ancho, alto}. */
async function girarImagen(blob, lim, mini) {
  const bmp = await abrirImagen(blob);
  let c = null;
  try {
    c = lienzo(bmp.height, bmp.width);
    const ctx = c.getContext('2d');
    ctx.translate(c.width, 0);
    ctx.rotate(Math.PI / 2);
    ctx.drawImage(bmp, 0, 0);
    bmp.close();
    dibujarMiniatura(mini, c);
    return await codificar(c, lim);
  } finally {
    bmp.close();
    if (c) c.width = c.height = 0;
  }
}

/** El origen de Mnemo que da el estado, solo si es `https://host[:puerto]` (si no, ningún enlace sale del panel). */
function origenSeguro(o) {
  if (typeof o !== 'string') return null;
  try {
    const u = new URL(o);
    return u.protocol === 'https:' && u.origin === o.replace(/\/+$/, '') ? u.origin : null;
  } catch { return null; }
}

function crearEnlace(d) {
  const a = document.createElement('a');
  if (d.tipo === 'interno') {
    a.href = url(d.ruta);
    a.dataset.ruta = ''; // lo atiende el escucha de clics de app.js: navega sin recargar
  } else {
    a.href = d.href;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.referrerPolicy = 'no-referrer';
    a.title = 'Se abre en Mnemo, en otra pestaña';
  }
  return a;
}

// ───────── Markdown mínimo a nodos ─────────
// Bloques: párrafos, títulos, listas (con un nivel de anidación), citas, código, tablas simples y reglas. En línea:
// negrita, cursiva, tachado, código y enlaces. Lo que no es esto queda como texto.

const RE_VALLA = /^ {0,3}(`{3,}|~{3,})(.*)$/;
const RE_TITULO = /^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/;
const RE_REGLA = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
const RE_ITEM = /^([ \t]*)([-*+]|\d{1,3}[.)])[ \t]+(.*)$/;
const RE_CITA = /^ {0,3}>[ \t]?(.*)$/;
const RE_SEPARADOR = /^[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/;
const MAX_FILAS = 300;
const MAX_COLUMNAS = 12;

const sangria = (s) => s.replace(/\t/g, '    ').match(/^ */)[0].length;
const esSeparador = (l) => l.includes('|') && l.includes('-') && RE_SEPARADOR.test(l);
const empiezaTabla = (lineas, i) => lineas[i].includes('|') && i + 1 < lineas.length && esSeparador(lineas[i + 1]);

function iniciaBloque(lineas, i) {
  const l = lineas[i];
  const item = RE_ITEM.exec(l);
  return RE_VALLA.test(l) || RE_TITULO.test(l) || RE_REGLA.test(l) || RE_CITA.test(l)
    || (item && sangria(item[1]) <= 3) || empiezaTabla(lineas, i);
}

/** Las celdas de una fila de tabla («| a | b |» → ['a', 'b']); «\|» es una barra dentro de la celda. */
function celdas(linea) {
  let s = linea.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|') && !s.endsWith('\\|')) s = s.slice(0, -1);
  const out = [];
  let actual = '';
  for (let i = 0; i < s.length; i++) {
    if (s[i] === '\\' && s[i + 1] === '|') { actual += '|'; i++; continue; }
    if (s[i] === '|') { out.push(actual.trim()); actual = ''; continue; }
    actual += s[i];
  }
  out.push(actual.trim());
  return out;
}
const alineacion = (c) => (/^:-+:$/.test(c) ? 'centro' : /^-+:$/.test(c) ? 'der' : '');

function lista(lineas, i) {
  const m0 = RE_ITEM.exec(lineas[i]);
  const ordenada = /\d/.test(m0[2]);
  const base = sangria(m0[1]);
  const items = [];
  const anexar = (t) => {
    const ult = items[items.length - 1];
    if (ult.sub) ult.sub.items[ult.sub.items.length - 1] += '\n' + t;
    else ult.texto += '\n' + t;
  };
  while (i < lineas.length) {
    const l = lineas[i];
    if (!l.trim()) {
      // Una línea en blanco sigue la lista si lo que viene después es de ella (otro ítem, o texto con sangría)
      let j = i + 1;
      while (j < lineas.length && !lineas[j].trim()) j++;
      const mj = j < lineas.length ? RE_ITEM.exec(lineas[j]) : null;
      if (mj && sangria(mj[1]) <= base + 1 && /\d/.test(mj[2]) === ordenada) { i = j; continue; }
      if (j < lineas.length && items.length && sangria(lineas[j]) >= base + 2) { i = j; continue; }
      break;
    }
    const m = RE_ITEM.exec(l);
    if (m && sangria(m[1]) <= base + 1) {
      if (/\d/.test(m[2]) !== ordenada) break;
      items.push({ texto: m[3], sub: null });
      i++;
      continue;
    }
    if (m && items.length) {
      const ult = items[items.length - 1];
      ult.sub ||= { ordenada: /\d/.test(m[2]), items: [] };
      ult.sub.items.push(m[3]);
      i++;
      continue;
    }
    if (!items.length) break;
    // Texto con sangría, o una línea suelta justo después de un ítem: es parte de ese ítem
    if (sangria(l) >= base + 2 || !iniciaBloque(lineas, i)) { anexar(l.trim()); i++; continue; }
    break;
  }
  return { bloque: { tipo: 'lista', ordenada, inicio: ordenada ? parseInt(m0[2], 10) : 1, items }, i };
}

/** El texto en bloques de Markdown ([{tipo, …}]), sin tocar el DOM. Al pintar por partes, los bloques que no cambiaron
 * (todos menos el último, casi siempre) conservan sus nodos. */
export function partirBloques(entrada) {
  const lineas = String(entrada ?? '').replace(/\r\n?/g, '\n').split('\n');
  const bloques = [];
  let i = 0;
  while (i < lineas.length) {
    const l = lineas[i];
    let m;
    if (!l.trim()) { i++; continue; }
    if ((m = RE_VALLA.exec(l))) {
      const valla = m[1];
      const fin = new RegExp(`^ {0,3}${valla[0] === '`' ? '`' : '~'}{${valla.length},}[ \\t]*$`);
      const cuerpo = [];
      i++;
      while (i < lineas.length && !fin.test(lineas[i])) cuerpo.push(lineas[i++]);
      const cerrado = i < lineas.length;
      if (cerrado) i++;
      bloques.push({ tipo: 'codigo', texto: cuerpo.join('\n'), cerrado });
      continue;
    }
    if ((m = RE_TITULO.exec(l))) { bloques.push({ tipo: 'titulo', nivel: m[1].length, texto: m[2] }); i++; continue; }
    if (RE_REGLA.test(l)) { bloques.push({ tipo: 'regla' }); i++; continue; }
    if (empiezaTabla(lineas, i)) {
      const cab = celdas(l).slice(0, MAX_COLUMNAS);
      const alin = celdas(lineas[i + 1]).map(alineacion);
      const filas = [];
      i += 2;
      while (i < lineas.length && lineas[i].trim() && lineas[i].includes('|')) {
        if (filas.length < MAX_FILAS) filas.push(celdas(lineas[i]));
        i++;
      }
      bloques.push({ tipo: 'tabla', cab, alin, filas });
      continue;
    }
    if (RE_CITA.test(l)) {
      const cuerpo = [];
      while (i < lineas.length && (m = RE_CITA.exec(lineas[i]))) { cuerpo.push(m[1]); i++; }
      bloques.push({ tipo: 'cita', texto: cuerpo.join('\n') });
      continue;
    }
    if ((m = RE_ITEM.exec(l)) && sangria(m[1]) <= 3) {
      const r = lista(lineas, i);
      bloques.push(r.bloque);
      i = r.i;
      continue;
    }
    const cuerpo = [l.trim()];
    i++;
    while (i < lineas.length && lineas[i].trim() && !iniciaBloque(lineas, i)) cuerpo.push(lineas[i++].trim());
    bloques.push({ tipo: 'parrafo', texto: cuerpo.join('\n') });
  }
  return bloques;
}

const RE_CODIGO = /(`+)([^`]|[^`][\s\S]*?[^`])\1(?!`)/y;
// La dirección admite un nivel de paréntesis, como CommonMark: «…/Yondó_(Antioquia)» (y «javascript:x(1)» se reconoce
// como enlace para descartarlo, en vez de quedar el Markdown a medias)
const RE_ENLACE = /\[((?:[^[\]\\\n]|\\.){1,400})\]\(\s*<?((?:[^\s<>()]|\([^\s<>()]*\)){1,2048})>?(?:\s+(?:"[^"\n]{0,300}"|'[^'\n]{0,300}'))?\s*\)/y;
const RE_AUTOENLACE = /<(https?:\/\/[^\s<>]{1,2048})>/y;
const RE_URL = /https?:\/\/[^\s<>()[\]{}"'`]{1,2048}/y;
const RE_ESCAPABLE = /[!-/:-@[-`{-~]/;
const LETRA = /[\p{L}\p{N}]/u;
const MAX_ANIDADO = 4;
const ALCANCE_ENFASIS = 4000; // un énfasis no se busca más allá: un texto con muchos «*» sueltos no se vuelve lento

/** Dónde cierra el énfasis que abre `marca` en `desde` (o -1): el cierre no va pegado a un espacio y, con «_», no está
 * dentro de una palabra (nombres_con_guiones no son cursiva). */
function cierre(t, marca, desde) {
  const tope = Math.min(t.length, desde + ALCANCE_ENFASIS);
  let j = desde + 1;
  for (;;) {
    j = t.indexOf(marca, j);
    if (j < 0 || j >= tope) return -1;
    const antes = t[j - 1];
    const despues = t[j + marca.length];
    const sencilla = marca.length === 1;
    const valido = antes && !/\s/.test(antes) && antes !== '\\'
      && (!sencilla || (antes !== marca && despues !== marca))
      && (marca[0] !== '_' || !despues || !LETRA.test(despues));
    if (valido) return j;
    j += 1;
  }
}

function enfasis(t, i, op, nivel) {
  const c = t[i];
  // «***texto***» (o «___texto___»): cursiva y negrita a la vez, con el cierre de tres marcas
  if (c !== '~' && t[i + 1] === c && t[i + 2] === c) {
    const sig = t[i + 3];
    const j = sig && !/\s/.test(sig) && sig !== c && !(c === '_' && i > 0 && LETRA.test(t[i - 1]))
      ? cierre(t, c.repeat(3), i + 3) : -1;
    if (j >= 0) {
      const em = el('em');
      const strong = el('strong');
      em.append(strong);
      enLinea(t.slice(i + 3, j), strong, op, nivel + 1);
      return { nodo: em, fin: j + 3 };
    }
  }
  const doble = t[i + 1] === c;
  if (c === '~' && !doble) return null;
  const marca = doble ? c + c : c;
  const desde = i + marca.length;
  const sig = t[desde];
  if (!sig || /\s/.test(sig) || sig === c) return null;
  if (c === '_' && i > 0 && LETRA.test(t[i - 1])) return null;
  const j = cierre(t, marca, desde);
  if (j < 0) return null;
  const nodo = el(c === '~' ? 's' : doble ? 'strong' : 'em');
  enLinea(t.slice(desde, j), nodo, op, nivel + 1);
  return { nodo, fin: j + marca.length };
}

/** Pinta en `padre` el texto en línea: los nodos se crean uno por uno (nunca se interpreta HTML). */
function enLinea(t, padre, op, nivel = 0) {
  let suelto = '';
  const soltar = () => { if (suelto) { padre.append(suelto); suelto = ''; } };
  let i = 0;
  while (i < t.length) {
    const c = t[i];
    if (c === '\\' && i + 1 < t.length && RE_ESCAPABLE.test(t[i + 1])) { suelto += t[i + 1]; i += 2; continue; }
    if (c === '\n') { soltar(); padre.append(document.createElement('br')); i++; continue; }
    if (c === '`') {
      RE_CODIGO.lastIndex = i;
      const m = RE_CODIGO.exec(t);
      if (m) {
        soltar();
        padre.append(el('code', null, m[2].length > 2 && m[2].startsWith(' ') && m[2].endsWith(' ') ? m[2].slice(1, -1) : m[2]));
        i = RE_CODIGO.lastIndex;
        continue;
      }
      // Un `código` abierto (todavía llega): las comillas quedan como texto
      while (t[i] === '`') suelto += t[i++];
      continue;
    }
    if ((c === '*' || c === '_' || c === '~') && nivel < MAX_ANIDADO) {
      const r = enfasis(t, i, op, nivel);
      if (r) { soltar(); padre.append(r.nodo); i = r.fin; continue; }
    }
    if (c === '[' && !op.sinEnlaces) {
      RE_ENLACE.lastIndex = i;
      const m = RE_ENLACE.exec(t);
      if (m) {
        soltar();
        const etiqueta = m[1].replace(/\\([[\]\\])/g, '$1');
        const d = destinoEnlace(m[2], op);
        // Un enlace que no es del panel ni de Mnemo queda como su texto, sin la dirección
        const destino = d ? crearEnlace(d) : padre;
        enLinea(etiqueta, destino, { ...op, sinEnlaces: true }, nivel + 1);
        if (d) padre.append(destino);
        i = RE_ENLACE.lastIndex;
        continue;
      }
    }
    if (c === '<' && !op.sinEnlaces) {
      RE_AUTOENLACE.lastIndex = i;
      const m = RE_AUTOENLACE.exec(t);
      if (m) {
        soltar();
        const d = destinoEnlace(m[1], op);
        if (d) padre.append(Object.assign(crearEnlace(d), { textContent: m[1] }));
        else padre.append(m[1]);
        i = RE_AUTOENLACE.lastIndex;
        continue;
      }
    }
    if ((c === 'h' || c === 'H') && !op.sinEnlaces && (i === 0 || !LETRA.test(t[i - 1]))) {
      RE_URL.lastIndex = i;
      const m = RE_URL.exec(t);
      if (m) {
        const dir = m[0].replace(/[.,;:!?»]+$/, '');
        const d = destinoEnlace(dir, op);
        if (d) {
          soltar();
          padre.append(Object.assign(crearEnlace(d), { textContent: dir }));
          i += dir.length;
          continue;
        }
      }
    }
    suelto += c;
    i++;
  }
  soltar();
}

function pintarBloque(b, op, nivel = 0) {
  switch (b.tipo) {
    case 'titulo': {
      const h = el(b.nivel <= 2 ? 'h3' : 'h4');
      enLinea(b.texto, h, op);
      return h;
    }
    case 'regla': return el('hr');
    case 'codigo': {
      const pre = el('pre');
      pre.append(el('code', null, b.texto));
      return pre;
    }
    case 'cita': {
      const q = el('blockquote');
      const internos = nivel < 2 ? partirBloques(b.texto) : [{ tipo: 'parrafo', texto: b.texto }];
      for (const x of internos) q.append(pintarBloque(x, op, nivel + 1));
      return q;
    }
    case 'lista': {
      const l = el(b.ordenada ? 'ol' : 'ul');
      if (b.ordenada && b.inicio > 1) l.start = b.inicio;
      for (const it of b.items.slice(0, MAX_FILAS)) {
        const li = el('li');
        enLinea(it.texto, li, op);
        if (it.sub) {
          const s = el(it.sub.ordenada ? 'ol' : 'ul');
          for (const x of it.sub.items.slice(0, MAX_FILAS)) {
            const sli = el('li');
            enLinea(x, sli, op);
            s.append(sli);
          }
          li.append(s);
        }
        l.append(li);
      }
      return l;
    }
    case 'tabla': {
      // La tabla se desplaza dentro de su caja: nunca ensancha el panel
      const caja = el('div', 'md-tabla');
      caja.tabIndex = 0;
      caja.setAttribute('role', 'region');
      caja.setAttribute('aria-label', 'Tabla');
      const tabla = el('table');
      const cabeza = el('thead');
      const fila = el('tr');
      const n = b.cab.length;
      b.cab.forEach((c, k) => {
        const th = el('th', b.alin[k] || null);
        th.scope = 'col';
        enLinea(c, th, op);
        fila.append(th);
      });
      cabeza.append(fila);
      const cuerpo = el('tbody');
      for (const f of b.filas) {
        const tr = el('tr');
        for (let k = 0; k < n; k++) {
          const td = el('td', b.alin[k] || null);
          enLinea(f[k] ?? '', td, op);
          tr.append(td);
        }
        cuerpo.append(tr);
      }
      tabla.append(cabeza, cuerpo);
      caja.append(tabla);
      return caja;
    }
    default: {
      const p = el('p');
      enLinea(b.texto, p, op);
      return p;
    }
  }
}

/** Repinta una parte de texto: solo los bloques que cambiaron (al llegar por partes, el último). */
function pintarTexto(parte, op) {
  const bloques = partirBloques(parte.fuente);
  const previos = parte.bloques;
  for (let k = 0; k < bloques.length; k++) {
    const clave = JSON.stringify(bloques[k]);
    if (previos[k]?.clave === clave) continue;
    const nodo = pintarBloque(bloques[k], op);
    if (previos[k]) { previos[k].nodo.replaceWith(nodo); previos[k] = { clave, nodo }; }
    else { parte.el.append(nodo); previos.push({ clave, nodo }); }
  }
  while (previos.length > bloques.length) previos.pop().nodo.remove();
}

// ───────── El asistente ─────────

let montado = null;

/** Monta el asistente una sola vez (app.js lo llama en cada vista): `ir` es el enrutador del panel, `rutaPanel(ruta)`
 * dice si una ruta es de RUTAS y si el rol la abre, e `insignias()` refresca las del menú. Devuelve {mostrar, ocultar}:
 * `mostrar` lo enseña si el estado lo permite (pide /api/agente/estado), `ocultar` lo esconde y corta lo que esté en
 * curso (la cuenta quedó pendiente). El estado vale unos minutos; antes se vuelve a pedir con EVENTO_ESTADO en window
 * (lo manda Ajustes) y al abrir el panel sin modelo. */
export function montarAgente({ ir, rutaPanel = () => null, insignias = () => {} } = {}) {
  if (montado) return montado;
  const listos = cargarEstilos();
  const caja = el('div', 'agente');
  caja.id = 'agente';
  montar(caja, html`
    <button type="button" id="agente-boton" class="agente-boton" aria-controls="agente-panel" aria-expanded="false" aria-label="Abrir el asistente" title="Asistente" hidden>${icono('agente')}<span class="agente-senal" hidden></span></button>
    <section id="agente-panel" class="agente-panel" role="dialog" aria-modal="false" aria-labelledby="agente-titulo" data-estado="listo" hidden>
      <header class="agente-cab">
        <span class="agente-sello" aria-hidden="true">${icono('agente')}</span>
        <div class="agente-titulos"><h2 id="agente-titulo">Asistente</h2><small id="agente-sub">Nueva conversación</small></div>
        <button type="button" class="btn fantasma chico agente-icono agente-hablar" id="agente-hablar" aria-pressed="false" aria-label="Leer las respuestas en voz alta" title="Leer las respuestas en voz alta" hidden>${icono('voz')}</button>
        <button type="button" class="btn fantasma chico agente-icono agente-lado" id="agente-lado" aria-pressed="false" aria-label="Fijar el asistente al lado de la vista" title="Fijar al lado" hidden>${icono('lado')}</button>
        <button type="button" class="btn fantasma chico agente-icono" id="agente-nueva" aria-label="Nueva conversación" title="Nueva conversación">${icono('nueva')}</button>
        <button type="button" class="btn fantasma chico agente-icono" id="agente-ver-historial" aria-label="Conversaciones anteriores" title="Conversaciones" aria-expanded="false" aria-controls="agente-historial">${icono('historial')}</button>
        <button type="button" class="btn fantasma chico agente-icono" id="agente-cerrar" aria-label="Cerrar el asistente" title="Cerrar">${icono('cerrar')}</button>
      </header>
      <section id="agente-historial" class="agente-historial" aria-labelledby="agente-historial-t" hidden>
        <div class="agente-historial-cab"><h3 id="agente-historial-t">Conversaciones</h3><button type="button" class="btn chico" id="agente-volver">Volver</button></div>
        <ul id="agente-lista" class="agente-lista"></ul>
        <p class="agente-historial-pie">Solo usted ve sus conversaciones. Se borran solas pasado el tiempo que fija el administrador.</p>
      </section>
      <div class="agente-cuerpo" id="agente-cuerpo">
        <div id="agente-mensajes" class="agente-mensajes" role="log" aria-live="polite" aria-label="Conversación con el asistente" tabindex="0"></div>
        <button type="button" class="agente-bajar" id="agente-bajar" aria-label="Ir al final de la conversación" title="Ir al final" hidden>${icono('abajo')}</button>
      </div>
      <form id="agente-form" class="agente-compositor" novalidate>
        <p class="agente-nota-pendiente" id="agente-nota-pendiente" hidden>Hay acciones esperando su aprobación. Si escribe otro mensaje, quedan sin aprobar.</p>
        <div class="agente-voz-estado" id="agente-voz-estado" hidden>
          <span class="agente-voz-onda" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>
          <p class="agente-voz-linea"><span id="agente-voz-texto"></span><span class="agente-voz-parcial" id="agente-voz-parcial" hidden></span></p>
          <button type="button" class="btn fantasma chico agente-voz-cancelar" id="agente-voz-cancelar" hidden>Cancelar</button>
        </div>
        <span class="sr" id="agente-voz-vivo" role="status" aria-live="polite"></span>
        <span class="sr" id="agente-adelanto-vivo" role="status" aria-live="polite"></span>
        <div class="agente-fotos" id="agente-fotos" role="group" aria-labelledby="agente-fotos-aviso" hidden>
          <p class="agente-fotos-aviso" id="agente-fotos-aviso">${icono('alerta')}<span></span></p>
          <div class="agente-fotos-botones">
            <button type="button" class="btn chico" id="agente-foto-camara">${icono('camara')}<span>Tomar foto</span></button>
            <button type="button" class="btn chico" id="agente-foto-galeria">${icono('galeria')}<span>Elegir de la galería</span></button>
          </div>
          <ul class="agente-fotos-lista" id="agente-fotos-lista"></ul>
          <p class="agente-fotos-estado" id="agente-fotos-estado" role="status" aria-live="polite"></p>
          <input type="file" id="agente-foto-camara-in" accept="image/*" capture="environment" tabindex="-1" hidden>
          <input type="file" id="agente-foto-galeria-in" accept="image/*" multiple tabindex="-1" hidden>
        </div>
        <div class="agente-fila">
          <label class="sr" for="agente-texto">Mensaje para el asistente</label>
          <button type="button" class="btn agente-adjuntar" id="agente-adjuntar" aria-label="Adjuntar fotos" title="Adjuntar fotos" aria-expanded="false" aria-controls="agente-fotos" hidden>${icono('camara')}<span class="agente-adjuntar-n" aria-hidden="true" hidden></span></button>
          <textarea id="agente-texto" rows="1" maxlength="4000" placeholder="Escriba su pregunta…" enterkeyhint="send" autocomplete="off" spellcheck="true"></textarea>
          <button type="button" class="btn agente-voz" id="agente-voz" aria-label="Preguntar por voz" title="Preguntar por voz" aria-pressed="false" hidden>${icono('microfono')}</button>
          <button type="submit" class="btn primario agente-enviar" id="agente-enviar" aria-label="Enviar" title="Enviar">${icono('enviar')}</button>
          <button type="button" class="btn agente-detener" id="agente-detener" hidden>${icono('detener')}<span>Detener</span></button>
        </div>
        <p class="agente-pie"><span id="agente-restantes"></span><span class="agente-ayuda">Enter envía · Mayús+Enter, otra línea</span></p>
      </form>
    </section>`);
  document.body.append(caja);

  const $ = (sel) => caja.querySelector(sel);
  const boton = $('#agente-boton'), senalEl = $('.agente-senal'), panel = $('#agente-panel'), sub = $('#agente-sub');
  const nuevaBtn = $('#agente-nueva'), verHistBtn = $('#agente-ver-historial'), cerrarBtn = $('#agente-cerrar');
  const hablarBtn = $('#agente-hablar'), ladoBtn = $('#agente-lado');
  const historial = $('#agente-historial'), listaHist = $('#agente-lista'), volverBtn = $('#agente-volver');
  const cuerpo = $('#agente-cuerpo'), log = $('#agente-mensajes'), bajarBtn = $('#agente-bajar'), form = $('#agente-form');
  const entrada = $('#agente-texto'), enviarBtn = $('#agente-enviar'), detenerBtn = $('#agente-detener');
  const notaPendiente = $('#agente-nota-pendiente'), restantes = $('#agente-restantes');
  const vozBtn = $('#agente-voz'), vozEstado = $('#agente-voz-estado'), vozTexto = $('#agente-voz-texto');
  const vozParcial = $('#agente-voz-parcial'), vozCancelar = $('#agente-voz-cancelar'), vozVivo = $('#agente-voz-vivo');
  // La respuesta inmediata para los lectores de pantalla: la conversación está «ocupada» (aria-busy) mientras dura el
  // turno y lo de adentro no se anuncia hasta que termina; esta región, fuera de ella, la anuncia en cuanto termina
  const adelantoVivo = $('#agente-adelanto-vivo');
  const ayuda = $('.agente-ayuda');
  // Las fotos adjuntas: el botón del cuadro de escribir, la bandeja con el aviso, los dos selectores y la lista
  const adjuntarBtn = $('#agente-adjuntar'), adjuntarN = $('.agente-adjuntar-n'), bandeja = $('#agente-fotos');
  const fotoCamaraBtn = $('#agente-foto-camara'), fotoGaleriaBtn = $('#agente-foto-galeria');
  const fotoCamaraIn = $('#agente-foto-camara-in'), fotoGaleriaIn = $('#agente-foto-galeria-in');
  const listaFotos = $('#agente-fotos-lista'), estadoFotos = $('#agente-fotos-estado');
  $('#agente-fotos-aviso > span').textContent = AVISO_FOTOS;
  // La barra fija del recorrido narrado: arriba de la conversación mientras suena uno
  montarBarraRecorrido(cuerpo, { el, ico });

  // ── Estado ──
  let info = null;            // GET /api/agente/estado, normalizado
  let infoT = 0;              // cuándo se leyó
  let leyendo = null;         // la lectura en curso (una sola)
  let estadoPendiente = false; // el estado cambió a mitad de un turno: se aplica al terminarlo
  let visible = false;        // app.js lo quiere a la vista (rol con permiso y sin cuenta pendiente)
  let abierto = false;
  let iniciado = false;       // ya se pintó la conversación guardada o la bienvenida
  let historialAbierto = false;
  let conv = null;            // id de la conversación actual
  let titulo = '';
  let actual = null;          // el mensaje del asistente donde van las partes nuevas: {el}
  let ultima = null;          // la última parte (texto o nota de progreso) que sigue recibiendo trozos
  let ronda = { partes: [], recortes: new Map() }; // lo pintado en la ronda en curso (para `descartar`)
  let turno = null;           // el turno en curso: {control, tipo, inicio, fin, error, …}
  let alLado = false;         // la persona fijó el panel al lado de la vista (pantallas anchas; `aplicarLado`)
  let presEnEspera = null;    // las órdenes de la presentación de este turno que esperan «Abrir de todos modos»
  let novedad = false;        // llegó algo con el panel cerrado
  let devolverFoco = false;   // tras una navegación pedida por el asistente, el foco vuelve al cuadro de texto
  let ultimaRuta = rutaActual();
  let seguir = true;          // el desplazamiento sigue el final (salvo que la persona haya subido)
  let numTarjeta = 0;
  let restaurado = false;     // ya se leyó lo guardado en la pestaña (abierto, conversación)
  let detenidoEn = 0;         // cuándo detuvo la persona el último turno
  let cargando = false;       // se está trayendo una conversación: no se envía nada a la anterior
  let vez = 0;                // cambia con cada conversación que se pinta: una respuesta tardía no pisa la nueva
  const chips = new Map();    // id del tool_use → chip
  const tarjetas = new Map(); // id del tool_use → tarjeta de aprobación
  let ultimoOk = null;        // el chip de la última herramienta que terminó: su gráfico va debajo
  // Las fotos adjuntas del cuadro de escribir, en orden. Viven en memoria (nunca en el almacenamiento del
  // navegador) y se van con el mensaje; el turno las guarda para «Reintentar» y «Nueva conversación». Cada una: {estado
  // ('preparando' | 'subiendo' | 'lista' | 'error'), lim (los topes con que se preparó), blob, ancho, alto, avisos, id
  // (de la bandeja), lectura (el estado que dio la bandeja), error, reintentar, enviada (llegó en un mensaje: quitarla
  // no la borra de la bandeja), quitada, control (corta la subida), item (sus nodos)}
  const fotos = [];
  let colaPreparar = Promise.resolve(); // se preparan de a una: en un celular económico no caben varias de 12 MP
  let colaSubir = Promise.resolve();    // y se suben de a una (con la señal del campo, la primera llega antes)
  let enviarAlSubir = null;   // se pidió enviar con fotos todavía subiendo: {voz}, y sale sola al terminar
  let bandejaAbierta = false;
  // Las respuestas habladas: la preferencia de la pestaña («Leer las respuestas en voz alta»), la voz de la ventana
  // (voz-panel.js: se toma la primera vez que hace falta y no se suelta) y el locutor, que dice en orden las frases del
  // turno. Mientras la presentación de esta ventana o el proyector tienen un plan sonando (no en pausa), espera: la
  // narración manda
  let hablar = false;
  let miVoz = null;
  let msjHablado = null;      // el mensaje cuya respuesta se está leyendo (se marca mientras suena)
  let salaLee = false;        // lo que se lee es para la sala (la presentación con su «Voz»): sigue sin la voz clonada
  const vozHablada = () => (miVoz ||= tomarVoz('respuestas'));
  // Sin la voz clonada para las respuestas (la sala oye la inmediata con la voz del navegador), cada frase va sin su
  // referencia: la voz no le pide nada a Mnemo (el panel la rechazaría) y la dice el navegador
  const conClonada = () => puedeHablar();
  const locutor = crearLocutor({
    voz: { decir: (t, o) => vozHablada().decir(t, conClonada() ? o : { ...o, ref: null }), callar: () => miVoz?.callar(),
      preparar: (i) => { if (conClonada()) vozHablada().preparar(i); } },
    // Un plan que suena aquí (o en el proyector), que no está en pausa: la frase espera. La de la respuesta inmediata no
    // espera al plan de aquí que, en su espera previa, le cede el turno (voz-panel.js)
    ocupada: ({ adelanto = false } = {}) => {
      const r = recorridoEnCurso();
      if (!r || r.fase === 'pausa') return false;
      if (r.donde === 'aqui') return !adelanto || vozHablada().narracionOcupada({ adelanto: true });
      return proyectorVivo();
    },
    alHablar: (v) => {
      if (v) msjHablado?.classList.add('hablando');
      else for (const m of log.querySelectorAll('.agente-msj.hablando')) m.classList.remove('hablando');
      // (lo que se lee para la sala no es de «Leer las respuestas»: el botón no lo marca)
      hablarBtn.toggleAttribute('data-hablando', v && !salaLee);
    },
    // La voz de la ventana sabe que suena la respuesta inmediata: el primer paso de un plan nuevo la espera
    alAdelanto: (v) => { try { vozHablada().marcarAdelanto(v); } catch (e) { console.error(e); } },
  });
  const sucias = new Set();   // partes de texto por repintar en el próximo cuadro
  let cuadro = 0;
  const op = { rutaPanel, origenMnemo: null };

  // Con algo escrito, fotos en el cuadro o un turno en curso, una sesión vencida abre el ingreso en un diálogo en vez
  // de recargar (las fotos solo están en la memoria de la pestaña)
  const conAlgo = () => !!entrada.value.trim() || fotos.length > 0 || !!turno;
  registrarPendiente(conAlgo);

  // ── Guardado en la pestaña (nada de la conversación: solo su id; y si la persona quiere oír las respuestas) ──
  function guardar() {
    try {
      sessionStorage.setItem(GUARDADO, JSON.stringify({ abierto, conversacion: conv, uid: sesion.uid, hablar, lado: alLado }));
    } catch { /* bloqueado */ }
  }
  function leerGuardado() {
    try {
      const g = JSON.parse(sessionStorage.getItem(GUARDADO) || 'null');
      if (g && typeof g === 'object' && g.uid === sesion.uid) {
        const id = Number.isInteger(g.conversacion) && g.conversacion > 0 ? g.conversacion : null;
        return { abierto: g.abierto === true, conversacion: id, hablar: g.hablar === true, lado: g.lado === true };
      }
    } catch { /* bloqueado o dañado */ }
    return { abierto: false, conversacion: null, hablar: false, lado: false };
  }

  // ── Estado del asistente para esta persona ──
  // `conexion`: la conexión con Mnemo (solo llega al administrador y al coordinador): {estado, motivo, modelo,
  // ofreceModelo} o null. Con ella se explica por qué no hay modelo (`motivo` «sin_configurar»)
  function normalizar(d) {
    const o = d && typeof d === 'object' ? d : {};
    const limite = o.limite && typeof o.limite === 'object' ? o.limite : {};
    const c = o.mnemo?.conexion && typeof o.mnemo.conexion === 'object' ? o.mnemo.conexion : null;
    return {
      disponible: o.disponible === true,
      motivo: texto(o.motivo, 40) || null,
      esAdmin: o.es_admin === true,
      escritura: o.escritura !== false,
      limite: { usados: entero(limite.usados), maximo: entero(limite.maximo) },
      mnemo: { activo: o.mnemo?.activo === true, origen: origenSeguro(o.mnemo?.origen) },
      // ¿el panel puede transcribir por Mnemo las preguntas por voz? (si no, las transcribe el navegador)
      dictado: o.dictado === true,
      // ¿esta persona puede oír las respuestas con la voz clonada de Mnemo? ({disponible, nombre, respuestas, automatica})
      voz: vozDelEstado(o.voz),
      conexion: c && ['sin_conectar', 'conectada', 'caida'].includes(c.estado)
        ? { estado: c.estado, motivo: texto(c.motivo, 40) || null, modelo: c.modelo === true,
          ofreceModelo: c.ofrece_modelo !== false } : null,
      sugerencias: (Array.isArray(o.sugerencias) ? o.sugerencias : []).map((s) => texto(s, 200).trim()).filter(Boolean)
        .slice(0, 6),
      // Las de cada sección del panel: {sección: [frases]} (solo las secciones conocidas, hasta 3 frases cada una)
      sugerenciasVista: Object.fromEntries(Object.entries(o.sugerencias_vista && typeof o.sugerencias_vista === 'object'
        ? o.sugerencias_vista : {}).filter(([k, v]) => SECCIONES.has(k) && Array.isArray(v))
        .map(([k, v]) => [k, v.map((s) => texto(s, 200).trim()).filter(Boolean).slice(0, 3)])),
      // ¿Puede adjuntar fotos (planillas o cualquier otra imagen), y con qué topes? (null: la cámara no se ofrece)
      adjuntos: limitesFotos(o.adjuntos),
    };
  }

  function leerEstado() {
    leyendo ||= (async () => {
      try {
        info = normalizar(await api.get('/api/agente/estado'));
        infoT = Date.now();
        // la voz de esta ventana (la narración del plan también) usa lo que dice el estado: no lo vuelve a pedir
        fijarInfoVoz(info.voz);
      } catch {
        infoT = Date.now() - VIGENCIA_ESTADO_MS + REINTENTO_ESTADO_MS; // se vuelve a intentar en un rato
      } finally {
        leyendo = null;
      }
    })();
    return leyendo;
  }

  /** Vuelve a pedir el estado aunque esté vigente: Ajustes avisó que cambió (EVENTO_ESTADO), un turno terminó con un
   * error que lo pudo cambiar o se abre el panel sin modelo (pudo conectarse en otra pestaña). La lectura que esté en
   * curso puede ser de antes del cambio (al volver de Mnemo, la de mostrar() sale a la vez que el canje del código y
   * suele terminar antes): se la espera y se pide otra. */
  async function releerEstado() {
    await listos;
    if (leyendo) await leyendo;
    await leerEstado();
    if (visible) aplicarEstado();
  }

  // El administrador ve el botón aunque no haya modelo (Mnemo sin conectar) o su rol esté apagado: adentro se explica qué
  // hacer
  const usable = () => !!info && (info.disponible || (info.esAdmin && info.motivo !== 'cuenta'));

  function aplicarEstado() {
    // A mitad de una respuesta el panel no cambia (la explicación borraría lo que está llegando): al terminar el turno
    if (turno) { estadoPendiente = true; return; }
    op.origenMnemo = info?.mnemo.origen || null;
    pintarRestantes();
    aplicarHablar();
    const util = visible && usable();
    caja.toggleAttribute('data-usable', util); // la barra del celular le hace lugar al botón (agente.css)
    boton.hidden = !util || abierto;
    if (!util) {
      // Se quedó sin modelo con el panel abierto (la conexión con Mnemo se cayó a mitad de una conversación): en vez de
      // cerrarlo de golpe, dice qué pasó; al cerrarlo, el botón ya no vuelve
      if (abierto && visible && info?.motivo === 'sin_configurar') {
        if (historialAbierto) verHistorial(false);
        pintarExplicacion();
        nuevaBtn.hidden = verHistBtn.hidden = true;
        return;
      }
      if (abierto) cerrar();
      return;
    }
    if (!info.disponible) pintarExplicacion();
    else if (iniciado && log.dataset.explicacion) {
      // Ya está disponible (se conectó Mnemo o se encendió para su rol): la explicación da paso a la conversación
      iniciado = false;
      delete log.dataset.explicacion;
      if (abierto) iniciar();
    }
    form.hidden = !info.disponible || historialAbierto;
    nuevaBtn.hidden = verHistBtn.hidden = !info.disponible;
    aplicarVoz();
    aplicarFotos();
  }

  /** ¿Se pueden oír las respuestas? El asistente está disponible y la voz clonada de Mnemo, ofrecida para esta persona
   * con «Leer respuestas» en Ajustes (`voz` del estado). */
  const puedeHablar = () => !!info?.disponible && info.voz.disponible && info.voz.respuestas;

  /** ¿La voz de la ventana está apagada? (el botón «Voz» de la presentación o el interruptor de la tarjeta del chat la
   * apagan: es la misma). Entonces las respuestas no se leen: el botón se ve apagado y el mensaje no pide la respuesta
   * hablada. La primera vez se sigue a la voz, para que el botón cambie con ella. */
  let siguiendoVoz = false;
  const vozApagada = () => {
    if (!puedeHablar()) return false;
    const v = vozHablada();
    if (!siguiendoVoz) { siguiendoVoz = true; v.alCambiar(() => aplicarHablar()); }
    return v.estado() === 'apagada';
  };

  /** El botón «Leer las respuestas en voz alta»: a la vista solo si se puede; apretado si la persona lo encendió y la
   * voz de la ventana no está apagada. */
  function aplicarHablar() {
    const puede = puedeHablar();
    const tenia = document.activeElement === hablarBtn;
    hablarBtn.hidden = !puede;
    const si = puede && hablar && !vozApagada();
    hablarBtn.setAttribute('aria-pressed', String(si));
    const nombre = info?.voz.nombre ? ` «${info.voz.nombre}»` : '';
    const t = si ? `Dejar de leer las respuestas en voz alta (con la voz clonada de Mnemo${nombre}, una voz sintética)`
      : `Leer las respuestas en voz alta (con la voz clonada de Mnemo${nombre}, una voz sintética)`;
    hablarBtn.title = t;
    hablarBtn.setAttribute('aria-label', t);
    if (!puede && !salaLee) locutor.callar();
    // Si se oculta con el foco puesto, el foco pasa a la conversación (en <body>, Escape ya no cerraría el panel)
    if (!puede && tenia && abierto) log.focus({ preventScroll: true });
  }

  /** ¿La acción pone un plan a narrar? (el plan guiado, la presentación automática) */
  const ponePlan = (a) => a?.tipo === 'recorrido' || a?.tipo === 'automatica'
    || (a?.tipo === 'presentacion' && a.op === 'recorrido');

  /** ¿La sala oye? Hay una presentación abierta en esta ventana (la pestaña del chat, el proyector o la pantalla en off)
   * o un proyector que maneja esta pestaña, con su «Voz» encendida: la voz de la ventana (la misma preferencia en todas
   * las ventanas de este navegador) no está apagada ni sin voces. Entonces la respuesta inmediata se dice (con la voz
   * clonada si lee las respuestas; si no, con la del navegador), aunque «Leer las respuestas» esté apagado: solo ella
   * (`contexto.voz_adelanto`), la respuesta sigue escrita. */
  function salaOye() {
    if (!info?.disponible) return false;
    if (!(presentacionLista() || proyectorVivo() || rutaActual() === '/presentacion')) return false;
    let e = null;
    try { e = vozHablada().estado(); } catch { return false; }
    return e === 'activa' || e === 'sin_activar';
  }

  async function mostrar() {
    visible = true;
    await listos;
    const viejo = Date.now() - infoT > VIGENCIA_ESTADO_MS;
    if (!info || (viejo && !turno)) await leerEstado();
    if (!visible) return;
    aplicarEstado();
    if (!usable() || restaurado) return;
    restaurado = true;
    const g = leerGuardado();
    conv = info.disponible ? g.conversacion : null;
    hablar = g.hablar;
    alLado = g.lado;
    aplicarHablar();
    if (g.abierto) abrir({ foco: false, releer: false }); // el estado se acaba de leer
  }

  function ocultar() {
    visible = false;
    locutor.callar();
    turno?.control.abort();
    dictado.cancelar();   // ni se sigue oyendo ni se espera una transcripción
    vaciarFotos();        // las fotos del cuadro salen de la memoria (la bandeja las borra sola al vencer)
    caja.removeAttribute('data-usable');
    boton.hidden = true;
    if (abierto) cerrar();
  }

  // ── Abrir y cerrar ──
  function abrir({ foco = true, releer = true } = {}) {
    if (!usable()) return;
    abierto = true;
    novedad = false;
    // Abierto con otra vista ya pedida (la dirección cambia antes de cargarla): su evento `vista` no lo pliega
    ultimaRuta = rutaActual();
    panel.hidden = false;
    boton.hidden = true;
    boton.setAttribute('aria-expanded', 'true');
    guardar();
    senal();
    ajustarTeclado();
    aplicarLado();
    if (!iniciado) iniciar();
    else refrescarBienvenida();   // la vista pudo cambiar con el panel cerrado
    alFinal(true);
    if (foco) (form.hidden ? cerrarBtn : entrada).focus({ preventScroll: true });
    // Sin modelo, se vuelve a preguntar: pudo conectarse Mnemo (o encenderse para su rol) en otra pestaña, que no avisa
    if (releer && !info.disponible) releerEstado();
  }

  /** `plegado`: no lo cerró la persona, se plegó para que se vea la vista (`plegar`): la respuesta se calla, pero la
   * inmediata que suena termina (el plan que se abre la espera). Lo mismo si lo que se lee es para la sala
   * (`salaLee`): cerrar el chat para ver la presentación entera no deja a la sala en silencio. */
  function cerrar({ foco = false, plegado = false } = {}) {
    if (vozOyendo()) dictado.cancelar();   // con el panel cerrado no se sigue oyendo
    // ni se sigue leyendo la respuesta (sin respuesta inmediata por terminar, `callarRespuesta` calla todo)
    if (plegado || salaLee) locutor.callarRespuesta();
    else locutor.callar();
    abierto = false;
    panel.hidden = true;
    boton.hidden = !(visible && usable());
    boton.setAttribute('aria-expanded', 'false');
    guardar();
    senal();
    aplicarLado();
    if (foco && !boton.hidden) {
      // En la ventana del proyector (vistas/presentacion.js) el teclado y el control remoto son de la presentación, que
      // ocupa la ventana: el foco vuelve a ella y no al botón (desde ahí las flechas no le llegaban, el espacio volvía a
      // abrir el chat delante de la sala y, con el foco a la vista, el botón no se atenuaba)
      const pres = 'proyector' in document.documentElement.dataset ? document.getElementById('pres-iframe') : null;
      (pres?.isConnected ? pres : boton).focus({ preventScroll: true });
    }
  }

  /** En el celular el panel tapa la vista: se pliega para que se vea lo que hizo el asistente (o la vista que se abrió). */
  function plegar() {
    if (abierto && esMovil()) cerrar({ plegado: true });
  }

  /** Hace `accion()`, que quita, oculta o desactiva `quitado` (lo que se acaba de usar: una tarjeta al decidir, una
   * sugerencia, «Continuar»…). Si el foco estaba ahí, pasa a la conversación: en <body>, Escape ya no cerraría el
   * panel. A la conversación y no al cuadro de texto: en el celular, el cuadro abriría el teclado. */
  function conservarFoco(quitado, accion) {
    const tenia = quitado.contains(document.activeElement);
    accion();
    const a = document.activeElement;
    if (tenia && abierto && !historialAbierto && (!panel.contains(a) || quitado.contains(a) || a.disabled)) {
      log.focus({ preventScroll: true });
    }
  }

  function iniciar() {
    iniciado = true;
    if (!info?.disponible) { pintarExplicacion(); return; }
    if (conv) abrirConversacion(conv, { silencioso: true });
    else pintarBienvenida();
  }

  // ── La señal del botón: algo espera con el panel cerrado ──
  function senal() {
    const pendientes = pendientesSinEnviar().length > 0;
    const s = abierto ? '' : pendientes ? 'pendiente' : turno ? 'trabajando' : novedad ? 'nuevo' : '';
    boton.dataset.senal = s;
    senalEl.hidden = !s;
    boton.setAttribute('aria-label', {
      pendiente: 'Abrir el asistente: hay una acción esperando su aprobación',
      trabajando: 'Abrir el asistente: está respondiendo',
      nuevo: 'Abrir el asistente: hay una respuesta nueva',
    }[s] || 'Abrir el asistente');
  }

  // ── Desplazamiento: sigue el final mientras la persona no suba a leer ──
  const pegado = () => log.scrollHeight - log.scrollTop - log.clientHeight < 48;
  log.addEventListener('scroll', () => {
    seguir = pegado();
    if (seguir) bajarBtn.hidden = true;
  }, { passive: true });
  function alFinal(forzar = false) {
    if (forzar || seguir) {
      log.scrollTop = log.scrollHeight;
      seguir = true;
      bajarBtn.hidden = true;
    } else if (!historialAbierto) {
      bajarBtn.hidden = false;
    }
  }
  bajarBtn.addEventListener('click', () => { alFinal(true); entrada.focus({ preventScroll: true }); });

  // Los trozos de texto se juntan y se pintan una vez por cuadro: el último bloque se rehace, los demás se quedan
  function programar() {
    if (!cuadro) cuadro = requestAnimationFrame(pintarSucias);
  }
  function pintarSucias() {
    cuadro = 0;
    for (const p of sucias) pintarTexto(p, op);
    sucias.clear();
    alFinal();
  }
  function vaciar() {
    if (cuadro) cancelAnimationFrame(cuadro);
    pintarSucias();
  }

  // ── La conversación en el DOM ──
  function limpiarConversacion() {
    vez++;
    cargando = false;
    locutor.callar();   // otra conversación (o ninguna): lo que se leía en voz alta se calla
    if (cuadro) cancelAnimationFrame(cuadro);
    cuadro = 0;
    sucias.clear();
    chips.clear();
    ultimoOk = null;
    tarjetas.clear();
    largos?.disconnect();
    actual = ultima = null;
    nuevaRonda();
    log.replaceChildren();
    delete log.dataset.explicacion;
    seguir = true;
    actualizarPendientes();
  }

  function fijarConversacion(id, t) {
    if (Number.isInteger(id) && id > 0) conv = id;
    titulo = texto(t, 120) || titulo;
    sub.textContent = conv ? titulo || 'Conversación' : 'Nueva conversación';
    sub.title = sub.textContent;
    guardar();
  }

  function nuevaRonda() {
    ronda = { partes: [], recortes: new Map() };
    ultima = null;
  }

  // Para los lectores de pantalla: quién dice cada mensaje
  function quien(clase, t) {
    const s = el('span', 'sr', t);
    s.dataset.quien = clase;
    return s;
  }

  /** El mensaje de la persona: `adjuntas`, las fotos que lleva (en vivo, con sus miniaturas) o cuántas eran (al
   * repintar una conversación guardada solo se sabe eso): un chip con la cámara y «n fotos adjuntas», arriba del
   * texto. */
  function agregarUsuario(t, adjuntas = []) {
    const m = el('div', 'agente-msj agente-persona');
    m.append(quien('usuario', 'Usted: '));
    const n = Array.isArray(adjuntas) ? adjuntas.length : adjuntas;
    if (n > 0) m.append(chipFotos(n, Array.isArray(adjuntas) ? adjuntas : []));
    if (t) m.append(el('p', null, t));
    log.append(m);
    actual = ultima = null;
    return m;
  }

  function chipFotos(n, lista) {
    const c = el('div', 'agente-fotos-chip');
    c.append(ico('camara'), el('span', null, n === 1 ? '1 foto adjunta' : `${num(n)} fotos adjuntas`));
    for (const f of lista) {
      const mini = f.item?.mini;
      if (!mini?.width) continue;
      const copia = document.createElement('canvas');
      copia.width = mini.width;
      copia.height = mini.height;
      copia.getContext('2d')?.drawImage(mini, 0, 0);
      copia.setAttribute('aria-hidden', 'true');
      c.append(copia);
    }
    return c;
  }

  function nuevoAsistente() {
    const m = el('div', 'agente-msj agente-respuesta');
    m.append(quien('asistente', 'Asistente: '));
    log.append(m);
    actual = { el: m };
    ultima = null;
    return actual;
  }
  const enAsistente = () => (actual || nuevoAsistente()).el;

  function aviseNovedad() {
    if (!abierto) { novedad = true; senal(); }
  }

  /** La parte que recibe los trozos de un tipo: la última si es de ese tipo, si no una nueva (de esta ronda). */
  function parte(tipo) {
    if (ultima?.tipo === tipo) {
      if (!ronda.partes.includes(ultima) && !ronda.recortes.has(ultima)) {
        ronda.recortes.set(ultima, tipo === 'texto' ? ultima.fuente.length : ultima.nodo.length);
      }
      return ultima;
    }
    let p;
    if (tipo === 'texto') {
      p = { tipo, el: el('div', 'agente-md'), fuente: '', bloques: [] };
    } else {
      p = { tipo, el: el('p', 'agente-progreso'), nodo: document.createTextNode('') };
      p.el.append(p.nodo);
    }
    enAsistente().append(p.el);
    ronda.partes.push(p);
    ultima = p;
    return p;
  }

  function agregarTexto(delta) {
    const p = parte('texto');
    p.fuente += delta;
    sucias.add(p);
    programar();
    aviseNovedad();
  }

  function agregarProgreso(delta) {
    parte('progreso').nodo.appendData(delta);
    programar();
  }

  // ── La respuesta inmediata: una o dos frases con la idea general, arriba de la respuesta de su turno ──
  const ET_ADELANTO = 'Respuesta inmediata';
  const ET_PREPARANDO = ' · preparando el detalle…';

  /** El recuadro de la respuesta inmediata, arriba del mensaje `msj` (después de «Asistente:», antes de lo demás): una
   * etiqueta y el texto, que entra como texto. `listo`: el turno ya terminó (o es de una conversación guardada). Lo que
   * dice que el detalle se prepara va aparte y escondido para los lectores de pantalla: al quitarlo, la etiqueta no
   * cambia ni se vuelve a anunciar. */
  function bloqueAdelanto(msj, { listo = false } = {}) {
    const b = el('div', 'agente-adelanto');
    const et = el('p', 'agente-adelanto-et', ET_ADELANTO);
    let prep = null;
    if (!listo) {
      prep = el('span', 'agente-adelanto-prep', ET_PREPARANDO);
      prep.setAttribute('aria-hidden', 'true');
      et.append(prep);
    }
    const p = el('p', 'agente-adelanto-texto');
    const nodo = document.createTextNode('');
    p.append(nodo);
    b.append(et, p);
    if (!listo) b.dataset.estado = 'preparando';
    const sr = msj.querySelector(':scope > .sr');
    if (sr) sr.after(b); else msj.prepend(b);
    return { el: b, et, prep, nodo };
  }

  /** `adelanto`: un trozo más de la respuesta inmediata del turno `t` (el recuadro se arma con el primero). */
  function agregarAdelanto(ev, t) {
    if (t.tipo !== 'mensaje') return;
    const trozo = texto(ev.texto, MAX_ADELANTO);
    if (!trozo || (t.adelanto && t.adelanto.nodo.length >= MAX_ADELANTO)) return;
    t.adelanto ||= bloqueAdelanto(t.msj || enAsistente());
    t.adelanto.nodo.appendData(trozo.slice(0, MAX_ADELANTO - t.adelanto.nodo.length));
    if (t.hablar && turno === t) locutor.empiezaAdelanto();
    programar();
    aviseNovedad();
  }

  /** `adelanto_fin`: terminó. Con `vacio`, no mostró nada (y si algo quedó a la vista, se quita); si no, se queda y,
   * si no se está diciendo en voz alta, se anuncia a los lectores de pantalla (una vez, fuera de la conversación). */
  function finAdelanto(ev, t) {
    const vacio = ev.vacio === true;
    if (vacio && t.adelanto) { t.adelanto.el.remove(); t.adelanto = null; }
    if (t.hablar && turno === t) locutor.terminaAdelanto(vacio);
    if (!t.hablar && !vacio && t.adelanto && turno === t) adelantoVivo.textContent = `${ET_ADELANTO}: ${t.adelanto.nodo.data}`;
  }

  /** El turno terminó: la respuesta inmediata ya no anuncia que se prepara el detalle. */
  function cerrarAdelanto(t) {
    if (!t.adelanto) return;
    t.adelanto.prep?.remove();
    t.adelanto.prep = null;
    delete t.adelanto.el.dataset.estado;
  }

  /** Una nota (aviso del servidor, resultado de una acción): gris si es informativa, ámbar si es una alerta. */
  function nota(t, nivel = 'info', { enRonda = false, dentro = null } = {}) {
    if (!t) return null;
    const n = el('p', `agente-nota ${nivel === 'alerta' ? 'alerta' : 'info'}`);
    n.append(ico(nivel === 'alerta' ? 'alerta' : 'info'), el('span', null, t));
    (dentro || enAsistente()).append(n);
    if (enRonda) ronda.partes.push({ tipo: 'nota', el: n });
    ultima = null;
    programar();
    return n;
  }

  /** Quita lo que pintó la ronda en curso: el servidor la repite (un error pasajero) o el modelo no siguió. */
  function descartar() {
    vaciar();
    for (const p of ronda.partes) {
      p.el.remove();
      if (p.tipo === 'chip') chips.delete(p.id);
      sucias.delete(p);
    }
    for (const [p, largo] of ronda.recortes) {
      if (p.tipo === 'texto') { p.fuente = p.fuente.slice(0, largo); pintarTexto(p, op); }
      else p.nodo.deleteData(largo, p.nodo.length - largo);
    }
    nuevaRonda();
  }

  /** `texto_ronda`: el texto final de la ronda en curso, cuando no coincide con lo que llegó por partes (con Mnemo los
   * trozos son un adelanto: vale el resultado). Reemplaza el texto de la ronda, sin tocar lo de rondas anteriores: va
   * en su primera parte de texto (o en una nueva) y las demás se quitan; vacío, la ronda queda sin texto. */
  function textoRonda(t) {
    vaciar();
    const quitar = (p) => {
      p.el.remove();
      sucias.delete(p);
      ronda.partes.splice(ronda.partes.indexOf(p), 1);
      if (ultima === p) ultima = null;
    };
    const propias = ronda.partes.filter((p) => p.tipo === 'texto');
    const heredadas = [...ronda.recortes].filter(([p]) => p.tipo === 'texto');
    for (const [p, largo] of heredadas) { p.fuente = p.fuente.slice(0, largo); sucias.add(p); }
    for (const p of propias.slice(1)) quitar(p);
    let destino = propias[0] || heredadas[0]?.[0] || null;
    if (destino && destino === propias[0]) destino.fuente = '';
    if (!destino && t) {
      // Una parte nueva, antes de las herramientas de la ronda (el modelo escribe y después las pide)
      destino = { tipo: 'texto', el: el('div', 'agente-md'), fuente: '', bloques: [] };
      const chip = ronda.partes.find((p) => p.tipo === 'chip' && p.el.isConnected);
      if (chip) chip.el.before(destino.el);
      else enAsistente().append(destino.el);
      ronda.partes.push(destino);
    }
    if (destino) {
      destino.fuente += t;
      if (!destino.fuente && ronda.partes.includes(destino)) quitar(destino);
      else sucias.add(destino);
    }
    programar();
    if (t) aviseNovedad();
  }

  // ── Herramientas: un chip por tool_use, con su estado ──
  const ICONOS_ESTADO = { ok: 'hecho', error: 'alerta', pendiente: 'reloj', rechazada: 'cerrar' };
  const TEXTO_ESTADO = { inicio: 'en curso', ok: 'listo', error: 'falló', pendiente: 'espera su aprobación',
    aprobada: 'aprobada, en curso', rechazada: 'rechazada' };

  function crearChip(id, nombre) {
    const c = { tipo: 'chip', id, el: el('div', 'agente-herr'), marca: el('span', 'agente-estado'), et: el('span', 'et'),
      res: el('span', 'res'), sr: el('span', 'sr'), estado: null, etiqueta: '' };
    c.el.title = nombre || '';
    const t = el('span', 'agente-herr-texto');
    t.append(c.et, c.res, c.sr);
    c.el.append(c.marca, t);
    return c;
  }

  function pintarChip(c, etiqueta, estado, resumen) {
    c.etiqueta = etiqueta || c.etiqueta;
    if (c.estado !== estado) {
      c.estado = estado;
      c.el.dataset.estado = estado;
      const enCurso = estado === 'inicio' || estado === 'aprobada';
      c.marca.replaceChildren(enCurso ? el('span', 'agente-giro') : ico(ICONOS_ESTADO[estado]));
    }
    c.et.textContent = c.etiqueta;
    c.res.textContent = resumen ? ` · ${resumen}` : '';
    c.sr.textContent = ` (${TEXTO_ESTADO[estado]})`;
  }

  function alHerramienta(ev) {
    const id = texto(ev.id, 100);
    const estado = ESTADOS.has(ev.estado) ? ev.estado : null;
    if (!id || !estado) return;
    const etiqueta = texto(ev.etiqueta, 120) || texto(ev.nombre, 64) || 'Herramienta';
    const resumen = texto(ev.resumen, 200);
    let c = chips.get(id);
    if (!c) {
      c = crearChip(id, texto(ev.nombre, 64));
      chips.set(id, c);
      enAsistente().append(c.el);
      ultima = null;
      if (estado === 'inicio') ronda.partes.push(c);
    }
    pintarChip(c, etiqueta, estado, resumen);
    if (estado === 'ok') ultimoOk = c;  // el servidor manda el gráfico de una herramienta justo después de su resultado
    pildoraPreparando({ nombre: texto(ev.nombre, 64), estado, resumen });
    const t = tarjetas.get(id);
    if (t) estadoTarjeta(t, estado, resumen);
    // Los resultados llegan al cerrar una ronda: lo que venga después es de la ronda siguiente
    if (estado !== 'inicio') nuevaRonda();
    programar();
  }

  /** Un resultado que llega en el turno (no al repintar una conversación guardada). El de la herramienta `presentacion`
   * (ir, visual, un plan, un control, la automática…) ya quedó guardado para la pantalla en off: si esa pantalla es
   * esta ventana (el asistente abierto al lado de la presentación), pregunta ya en vez de esperar su sondeo. */
  function resultadoEnVivo(ev) {
    if (ev?.estado !== 'ok' || ev.nombre !== 'presentacion') return;
    try { puente.pedirPantalla?.(); } catch (e) { console.error(e); }
  }

  // ── Tarjetas de aprobación ──
  const pendientesSinEnviar = () => [...tarjetas.values()].filter((t) => !t.final && !t.enviada);

  // Un dato más alto que su recuadro se desplaza dentro de él (agente.css): se marca (`data-mas`), la tarjeta pide
  // leerlo entero antes de aprobar y se puede recorrer con el teclado. Se mide cuando se ve y cada vez que cambia de
  // tamaño (se abre el panel, cambia el ancho); la marca va en el cuadro siguiente, así no realimenta al observador
  const largos = typeof ResizeObserver === 'function' ? new ResizeObserver((es) => {
    const dds = es.map((e) => e.target);
    requestAnimationFrame(() => dds.forEach(marcarLargo));
  }) : null;
  function marcarLargo(dd) {
    if (!dd.isConnected) return;
    const mas = dd.scrollHeight - dd.clientHeight > 1;
    dd.toggleAttribute('data-mas', mas);
    if (mas) dd.tabIndex = 0;
    else dd.removeAttribute('tabindex');
  }

  /** `detalle`: las filas de filasTarjeta() (o null si no se pueden mostrar enteras); `bloqueo`: por qué no se puede
   * aprobar (bloqueoTarjeta()), o null: con él no hay «Aprobar». */
  function crearTarjeta({ id, titulo: t, detalle, aviso, bloqueo }) {
    const n = ++numTarjeta;
    const art = el('article', 'agente-tarjeta');
    art.dataset.estado = 'pendiente';
    art.setAttribute('aria-labelledby', `agente-tarjeta-${n}`);
    const h = el('h3', null, t);
    h.id = `agente-tarjeta-${n}`;
    art.append(el('p', 'agente-tarjeta-et', 'Necesita su aprobación'), h);
    const bloqueada = bloqueo != null;
    if (detalle?.length) {
      const dl = el('dl');
      for (const [k, v] of detalle) {
        const fila = el('div');
        const dd = el('dd', null, v || '—');
        fila.append(el('dt', null, k || '—'), dd);
        dl.append(fila);
        largos?.observe(dd);
      }
      const largo = el('p', 'agente-tarjeta-largo', 'Desplace los datos largos para leerlos enteros antes de aprobar.');
      art.append(dl, largo);
    }
    if (bloqueada) {
      const b = el('p', 'agente-tarjeta-aviso agente-tarjeta-no-cabe');
      b.append(ico('alerta'), el('span', null, bloqueo));
      art.append(b);
    }
    if (aviso) {
      const a = el('p', 'agente-tarjeta-aviso');
      a.append(ico('alerta'), el('span', null, aviso));
      art.append(a);
    }
    const botones = el('div', 'agente-tarjeta-botones');
    const si = el('button', 'btn primario', 'Aprobar');
    const no = el('button', 'btn', 'Rechazar');
    si.type = no.type = 'button';
    si.setAttribute('aria-pressed', 'false');
    no.setAttribute('aria-pressed', 'false');
    si.hidden = si.disabled = bloqueada;
    botones.append(si, no);
    const linea = el('p', 'agente-tarjeta-estado');
    linea.setAttribute('aria-live', 'polite');
    art.append(botones, linea);
    const tarjeta = { id, el: art, si, no, botones, linea, bloqueada, decision: null, enviada: false, final: false };
    si.addEventListener('click', () => decidir(tarjeta, true));
    no.addEventListener('click', () => decidir(tarjeta, false));
    return tarjeta;
  }

  function alConfirmar(ev, { dentro = null } = {}) {
    const id = texto(ev.id, 100);
    if (!id || tarjetas.has(id)) return;
    const t = crearTarjeta({ id, titulo: texto(ev.titulo, 200) || 'Confirmar acción', detalle: filasTarjeta(ev.detalle),
      aviso: texto(ev.aviso, 500), bloqueo: bloqueoTarjeta(ev) });
    tarjetas.set(id, t);
    (dentro || enAsistente()).append(t.el);
    nuevaRonda();
    actualizarPendientes();
    aviseNovedad();
    programar();
  }

  function actualizarPendientes() {
    const hay = pendientesSinEnviar().length > 0;
    notaPendiente.hidden = !hay || !!turno;
    for (const t of tarjetas.values()) {
      if (t.final) continue;
      t.no.disabled = t.enviada || !!turno;
      t.si.disabled = t.bloqueada || t.no.disabled;
    }
    senal();
  }

  function decidir(t, aprobar) {
    if (t.final || t.enviada || turno || (aprobar && t.bloqueada)) return;
    t.decision = aprobar;
    t.si.setAttribute('aria-pressed', String(aprobar));
    t.no.setAttribute('aria-pressed', String(!aprobar));
    const lote = pendientesSinEnviar();
    const faltan = lote.filter((x) => x.decision === null).length;
    if (faltan) {
      const cuantas = faltan === 1 ? 'otra acción' : `${faltan} acciones`;
      t.linea.textContent = `${aprobar ? 'Aprobada' : 'Rechazada'}. Falta decidir ${cuantas}: se envían juntas.`;
      return;
    }
    conservarFoco(t.botones, () => enviarDecisiones(lote)); // sus botones se desactivan
  }

  function estadoTarjeta(t, estado, resumen) {
    if (estado === 'pendiente' || t.final) return;
    t.el.dataset.estado = estado;
    t.botones.hidden = true;
    const textos = {
      aprobada: 'Aprobada. Guardando…',
      ok: `Hecho${resumen ? ` · ${resumen}` : ''}`,
      error: `No se pudo${resumen ? `: ${resumen}` : ''}`,
      rechazada: resumen === 'No aprobada' ? 'Sin aprobar: escribió otro mensaje.' : 'Rechazada. No se hizo nada.',
      inicio: 'En curso…',
    };
    t.linea.textContent = textos[estado] || '';
    if (estado !== 'aprobada' && estado !== 'inicio') t.final = true;
    actualizarPendientes();
  }

  function enviarDecisiones(lote) {
    if (!lote.length || turno || !conv) return;
    for (const t of lote) {
      t.enviada = true;
      t.linea.textContent = t.decision ? 'Aprobada. Enviando…' : 'Rechazada. Enviando…';
    }
    actualizarPendientes();
    // Lo que el asistente diga después va en el mismo mensaje que las tarjetas
    const msj = lote[lote.length - 1].el.closest('.agente-msj');
    if (msj) { actual = { el: msj }; ultima = null; }
    const decisiones = lote.map((t) => ({ id: t.id, aprobar: t.decision }));
    // la respuesta que sigue a la aprobación también se oye, si se están leyendo (aprobar no trae respuesta inmediata:
    // para la sala no se lee nada)
    const leer = puedeHablar() && hablar && !vozApagada();
    correr('/api/agente/confirmaciones', { conversacion: conv, decisiones, ...(leer ? { voz: true } : {}) },
      { tipo: 'confirmacion', lote, msj: enAsistente(), hablar: leer });
  }

  // ── Acciones que pide el servidor ──
  function accion(a) {
    if (!a || typeof a !== 'object') return;
    if (a.tipo === 'navegar') navegar(a);
    else if (a.tipo === 'recargar') recargar();
    else if (a.tipo === 'insignias') { try { insignias(); } catch (e) { console.error(e); } }
    else if (a.tipo === 'mapa') mapa(a);
    else if (a.tipo === 'presentacion') presentacion(a);
    else if (a.tipo === 'recorrido') tarjetaRecorrido(a);
    else if (a.tipo === 'automatica') franjaAutomatica(a);
    else if (a.tipo === 'grafico') grafico(a);
  }

  // ── Los gráficos de la analítica (agente-graficos.js): los arma el servidor con las cifras que calculó ──
  // El módulo (con graficos.js, el del Tablero) se carga con el primer gráfico: la mayoría de las conversaciones no
  // tiene ninguno
  let modGraficos = null;
  /** Pone el gráfico `a` debajo del chip de la herramienta que lo armó (`chip`: en vivo, la última que terminó, porque
   * el servidor manda la acción justo después de su resultado; al repintar, la de la parte), después de los que ese
   * chip ya tenga: así queda en el mismo lugar en vivo y al volver a abrir la conversación, aunque el texto que sigue
   * llegue mientras carga el módulo. Sin chip, al final del mensaje. Lo que no cumple el contrato no se dibuja: el chip
   * ya dice qué se hizo. */
  function grafico(a, chip = ultimoOk) {
    const esta = vez;
    const dentro = chip?.el.isConnected ? null : enAsistente();
    modGraficos ||= import('./agente-graficos.js');
    modGraficos.then((m) => {
      if (esta !== vez) return; // mientras tanto se pintó otra conversación
      const fig = m.pintarGrafico(a);
      if (!fig) return;
      if (chip?.el.isConnected) {
        let antes = chip.el;
        while (antes.nextElementSibling?.classList.contains('agente-grafico')) antes = antes.nextElementSibling;
        antes.after(fig);
      } else if (dentro?.isConnected) {
        dentro.append(fig);
        if (ultima && dentro.contains(ultima.el)) ultima = null; // lo que siga del texto va debajo del gráfico
      } else {
        return;
      }
      programar();
      aviseNovedad();
    }, (e) => {
      modGraficos = null; // se reintenta con el próximo
      console.error(e);
    });
  }

  // ── La presentación automática: la franja con «Detener» (agente-recorrido.js) ──
  function franjaAutomatica(a) {
    const v = automaticaValida(a);
    if (!v) return;   // el chip de la herramienta ya dice qué se hizo
    enAsistente().append(crearFranjaAutomatica(v, { el, ico }).el);
    ultima = null;
    programar();
  }

  // ── El plan guiado (el recorrido narrado): la tarjeta del chat (agente-recorrido.js) ──
  // Los recorridos que llegaron a esta pestaña (los últimos 3), para volver a reproducirlos o reanudarlos
  const recorridosGuardados = new Map();
  function guardarRecorrido(r) {
    recorridosGuardados.delete(r.id);
    recorridosGuardados.set(r.id, r);
    while (recorridosGuardados.size > 3) recorridosGuardados.delete(recorridosGuardados.keys().next().value);
  }
  function tarjetaRecorrido(a) {
    const v = tarjetaValida(a);
    if (!v) {
      nota('El asistente armó un plan que no se puede mostrar aquí.', 'alerta');
      return;
    }
    // el plan en flujo vuelve con el mismo id cada vez que crece: la tarjeta que ya está en el chat suma sus pasos
    if (tarjetaDe(v.id)?.crecer(v)) return;
    const t = crearTarjetaRecorrido(v, {
      el, ico,
      // las frases de cada paso, ya partidas (la tarjeta resalta la que suena): las del recorrido de esta pestaña
      frases: (rid) => recorridosGuardados.get(rid)?.escenas.map((e) => e.frases) ?? null,
      // una sugerencia se envía como mensaje de la persona (con un turno en curso, queda escrita para enviarla)
      alSugerencia: (s) => {
        if (turno) { entrada.value = s; entrada.focus(); entrada.dispatchEvent(new Event('input')); } else enviar(s);
      },
      // «Volver a reproducir» le pide al servidor que lo vuelva a armar y llega con el id nuevo (`nuevo`): se reproduce
      // el guardado con ese id (y se guarda así, para volver a reproducirlo otra vez). «Reanudar» sigue con el mismo
      reproducir: (rid, desde, nuevo) => {
        const r = recorridosGuardados.get(rid);
        if (!r) return false;
        const x = typeof nuevo === 'string' && nuevo !== rid ? { ...r, id: nuevo } : r;
        presentacion({ tipo: 'presentacion', op: 'recorrido', recorrido: x, ...(desde > 1 ? { desde } : {}) });
        return true;
      },
      guardado: (rid) => recorridosGuardados.has(rid),
    });
    enAsistente().append(t.el);
    ultima = null;
    programar();
    // El plan recién llegado queda a la vista aunque la persona haya subido a leer: va a empezar a sonar en la sala y
    // ahí están sus pasos y sus controles. Después el chat no se mueve solo por él: la lista de pasos de la tarjeta
    // tiene su propio desplazamiento
    alFinal(true);
    // El plan suena en la pantalla en off de ESTA ventana (el asistente abierto al lado de ella): en el celular el panel
    // la tapa entera, así que se pliega, como cuando suena en la pestaña (`aplicarPresentacion`). Solo en vivo: al
    // repintar una conversación guardada no se llega aquí
    if (v.destino === 'pantalla_off' && 'presOff' in document.documentElement.dataset) plegar();
  }

  // La píldora «El asistente prepara la explicación…» en la presentación: cuando el asistente leyó el guion de un
  // capítulo (va a armar un recorrido, unos segundos), si la presentación está a la vista y no suena nada. Se apaga
  // sola con la narración, a los 25 s o al terminar el turno
  let pildora = false;
  function pildoraPreparando(ev) {
    if (ev.nombre !== 'presentacion' || ev.estado !== 'ok' || !texto(ev.resumen).startsWith('Guion de ')) return;
    if (!(presentacionLista() || proyectorVivo()) || recorridoEnCurso() || recorridoDelChat()) return;
    pildora = true;
    accionesPresentacion([{ tipo: 'presentacion', op: 'preparando', activar: true }]).catch(() => {});
  }
  function apagarPildora() {
    if (!pildora) return;
    pildora = false;
    if (presentacionLista() || proyectorVivo()) {
      accionesPresentacion([{ tipo: 'presentacion', op: 'preparando', activar: false }]).catch(() => {});
    }
  }

  function navegar(a) {
    const ruta = texto(a.ruta, 700);
    const d = ruta.startsWith('/') ? destinoEnlace(ruta, op) : null;
    if (d?.tipo !== 'interno') {
      nota('El asistente pidió abrir una dirección que no es una vista del panel (o que su rol no abre): no la abrí.',
        'alerta');
      return;
    }
    // Con el mapa ya abierto y listo, ir() lo destruiría y lo volvería a crear (unos 8 s, perdiendo lo resaltado): sus
    // filtros se aplican sobre el mismo mapa. Una zona (área o polígono en la URL) sí necesita la navegación.
    const [camino, consulta = ''] = d.ruta.split('?');
    const params = new URLSearchParams(consulta);
    if (camino === '/mapa' && rutaActual() === '/mapa' && mapaListo() && !params.has('area_id') && !params.has('poligono')) {
      mapa({ acciones: [{ tipo: 'filtros', valores: Object.fromEntries(params), reemplazar: true }] });
      return;
    }
    const abrirla = () => {
      if (esMovil()) plegar();
      else devolverFoco = panel.contains(document.activeElement);
      ir(d.ruta, { reemplazar: d.ruta === rutaActual() + location.search });
    };
    if (vistaLibre('otra vista', abrirla)) abrirla();
  }

  /** Con cambios sin guardar en la vista (la ficha a medio editar, un formulario), el asistente no la cambia: se
   * perderían sin preguntar. Lo dice, con «Abrir de todos modos» (`abrir`). true si la vista se puede cambiar. */
  function vistaLibre(que, abrir) {
    if (!hayCambiosSinGuardar(conAlgo)) return true;
    const n = nota(`El asistente pidió abrir ${que}, pero esta vista tiene cambios sin guardar: para no perderlos, `
      + 'no la cambié. Guárdelos o descártelos y vuelva a pedírselo.', 'alerta');
    const b = el('button', 'btn chico agente-reintentar', 'Abrir de todos modos');
    b.type = 'button';
    b.addEventListener('click', () => conservarFoco(b, () => { b.remove(); abrir(); }));
    n?.append(b);
    return false;
  }

  function recargar() {
    // El mapa no se rehace: perdería lo que el asistente acaba de poner en él (vuelos, resaltados)
    if (rutaActual() === '/mapa') return;
    if (hayCambiosSinGuardar(conAlgo)) {
      nota('La vista tiene cambios sin guardar: no la recargué. Guárdelos o descártelos para ver lo nuevo.');
      return;
    }
    devolverFoco = panel.contains(document.activeElement);
    ir(rutaActual() + location.search, { reemplazar: true });
  }

  function mapa(a) {
    const acciones = (Array.isArray(a.acciones) ? a.acciones : [])
      .filter((x) => x && typeof x === 'object' && !Array.isArray(x) && typeof x.tipo === 'string').slice(0, 20);
    if (!acciones.length) return;
    const dentro = enAsistente();
    // Sin el mapa abierto, accionesMapa navega a /mapa: con cambios sin guardar, solo si la persona lo pide
    const aplicar = () => aplicarMapa(acciones, dentro);
    if (mapaListo() || rutaActual() === '/mapa' || vistaLibre('el mapa', aplicar)) aplicar();
  }

  function aplicarMapa(acciones, dentro) {
    if (esMovil()) plegar();
    else if (rutaActual() !== '/mapa') devolverFoco = panel.contains(document.activeElement);
    accionesMapa(acciones, { navegar: ir }).then((res) => {
      const malas = (Array.isArray(res) ? res : []).filter((r) => r && r.ok === false);
      if (!malas.length) return;
      const motivos = malas.map((r) => texto(r.error, 120) || texto(r.tipo, 30)).filter(Boolean).join('; ');
      const cuantos = malas.length === 1 ? 'Un cambio no se pudo aplicar' : `${malas.length} cambios no se pudieron aplicar`;
      nota(`${cuantos} en el mapa${motivos ? `: ${motivos}` : ''}.`, 'alerta', { dentro });
    }, (e) => {
      nota(`El mapa no aplicó los cambios: ${texto(e?.message, 160) || 'no terminó de cargar'}.`, 'alerta', { dentro });
    });
  }

  /** La presentación de la propuesta (vistas/presentacion.js, por el puente agente-presentacion.js). Con una ventana de
   * proyector abierta la acción va allá y esta pestaña no cambia de vista; si no, se abre /presentacion (con cambios
   * sin guardar, solo si la persona lo pide). Las órdenes de un mismo turno que esperan ese permiso van en una sola
   * nota (`presEnEspera`) y su «Abrir de todos modos» las aplica todas, en orden: el asistente suele mandar `ir` y
   * después `explicar`, y con una nota por orden el primer botón abría el paso sin su explicación y el segundo, tocado
   * más tarde, la ponía sobre el paso que estuviera en pantalla. */
  function presentacion(a) {
    const p = accionPresentacion(a);
    if (!p) {
      nota('El asistente pidió algo que la presentación no hace: no lo apliqué.', 'alerta');
      return;
    }
    if (p.op === 'recorrido') { guardarRecorrido(p.recorrido); pildora = false; }
    // la píldora «El asistente prepara la explicación…» que pide el servidor (el plan en flujo, antes de su primer paso)
    if (p.op === 'preparando') {
      if (!p.activar) { apagarPildora(); return; }
      if (!(presentacionLista() || proyectorVivo()) || recorridoEnCurso() || recorridoDelChat()) return;
      pildora = true;
    }
    // Detener un recorrido que no suena en este navegador (el servidor lo cerró porque el asistente pidió otra cosa, y
    // sonaba en otro lado o ya había terminado): no hay nada que hacer, y no se abre la presentación para eso
    if (p.op === 'control_recorrido' && p.accion === 'detener' && recorridoEnCurso()?.rid !== p.rid) return;
    // Detrás de las que ya esperan en este turno, aunque ahora se pudiera: se aplican en el orden en que llegaron
    if (presEnEspera && turno && presEnEspera.turno === turno) {
      presEnEspera.lista.push(p);
      return;
    }
    const dentro = enAsistente();
    const lista = [p];
    const abrir = () => {
      if (presEnEspera?.lista === lista) presEnEspera = null;
      aplicarPresentacion(lista, dentro, { forzar: true });
    };
    if (proyectorVivo() || presentacionLista() || rutaActual() === '/presentacion') aplicarPresentacion(lista, dentro);
    else if (vistaLibre('la presentación', abrir)) aplicarPresentacion(lista, dentro);
    else presEnEspera = { lista, turno };
  }

  /** Aplica `lista` (acciones ya validadas). Sin `forzar` (la persona no tocó «Abrir de todos modos»), si hay que abrir
   * la vista aquí porque el proyector se cerró sin avisar, se respetan los cambios sin guardar como en `presentacion`. */
  function aplicarPresentacion(lista, dentro, { forzar = false } = {}) {
    // En el celular el asistente tapa la vista: se pliega para que se vea la presentación entera (con proyector, no
    // hace falta: se ve en la otra pantalla)
    if (!proyectorVivo()) {
      if (esMovil()) plegar();
      else if (rutaActual() !== '/presentacion') devolverFoco = panel.contains(document.activeElement);
    }
    const navegar = forzar ? ir : (ruta) => { if (vistaLibre('la presentación', () => ir(ruta))) ir(ruta); };
    accionesPresentacion(lista, { navegar }).then((res) => {
      const malas = (Array.isArray(res) ? res : []).filter((r) => r && r.ok === false);
      if (!malas.length) return;
      const motivos = [...new Set(malas.map((r) => texto(r.error, 160) || 'no se pudo'))].join('; ');
      nota(`La presentación no aplicó ${malas.length === 1 ? 'el cambio' : `${malas.length} cambios`}: ${motivos}.`, 'alerta', { dentro });
    }, (e) => {
      nota(`La presentación no aplicó el cambio: ${texto(e?.message, 160) || 'no terminó de cargar'}.`, 'alerta', { dentro });
    });
  }

  // ── El turno: un mensaje o una aprobación, en flujo ──
  function alEvento(ev, t) {
    switch (ev.tipo) {
      case 'inicio':
        t.inicio = true;
        fijarConversacion(ev.conversacion, ev.titulo);
        if (t.hablar) locutor.fijarConversacion(conv);
        nuevaRonda();
        break;
      case 'progreso': if (texto(ev.texto)) agregarProgreso(texto(ev.texto)); break;
      case 'texto': {
        // Con el tope de `texto_ronda`, no el de 4 000: con Mnemo un solo trozo puede traer el texto entero de la ronda
        // (un proveedor sin flujo, o lo que faltaba al final) y nada lo corrige después
        const trozo = texto(ev.texto, MAX_TEXTO_RONDA);
        if (trozo) agregarTexto(trozo);
        break;
      }
      case 'texto_ronda': if (typeof ev.texto === 'string') textoRonda(texto(ev.texto, MAX_TEXTO_RONDA)); break;
      // La respuesta inmediata: su texto (arriba de la respuesta), sus frases (antes que las de la respuesta) y su fin
      case 'adelanto': agregarAdelanto(ev, t); break;
      case 'adelanto_frase': if (t.hablar && turno === t) locutor.fraseAdelanto(ev); break;
      case 'adelanto_fin': finAdelanto(ev, t); break;
      case 'herramienta':
        alHerramienta(ev);
        resultadoEnVivo(ev);
        break;
      case 'accion':
        // un plan en la presentación (o la automática) va a narrar: la respuesta que se leía se calla. La inmediata que
        // suena termina: el primer paso la espera. En el proyector o en la pantalla en off de otra ventana (u otro
        // equipo), que no la pueden esperar, se calla también
        if (t.hablar && ponePlan(ev.accion)) {
          const remota = proyectorVivo()
            || (ev.accion?.destino === 'pantalla_off' && !('presOff' in document.documentElement.dataset));
          if (remota) locutor.callar();
          else locutor.callarRespuesta();
        }
        accion(ev.accion);
        nuevaRonda();
        break;
      // Las respuestas habladas (locutor.js): una frase firmada para decir, o las que ya no valen
      case 'frase': if (t.hablar && turno === t) locutor.frase(ev); break;
      case 'frases_descartar': if (t.hablar && turno === t) locutor.descartar(ev.desde); break;
      case 'frases_ronda': if (t.hablar && turno === t) locutor.ronda(ev.desde); break;
      case 'confirmar': alConfirmar(ev); break;
      case 'descartar': descartar(); break;
      // Es de la ronda (y se va con ella si se repite) solo si llega en medio de ella, como el paso a un modelo de
      // respaldo; uno de antes de la primera ronda (Mnemo no respondió) o de entre rondas se queda
      case 'aviso':
        nota(texto(ev.texto, 600), ev.nivel === 'alerta' ? 'alerta' : 'info', { enRonda: ronda.partes.length > 0 });
        break;
      case 'error':
        t.error = { mensaje: texto(ev.mensaje, 400) || 'El asistente falló al responder.', codigo: texto(ev.codigo, 40) };
        break;
      case 'fin':
        t.fin = { motivo: texto(ev.motivo, 20) };
        if (ev.limite && typeof ev.limite === 'object' && info) {
          info.limite = { usados: entero(ev.limite.usados), maximo: entero(ev.limite.maximo) };
          pintarRestantes();
        }
        break;
      default: break; // `latido` y lo que todavía no se conoce
    }
  }

  function ponerEstado() {
    const ocupado = !!turno;
    panel.dataset.estado = ocupado ? 'respondiendo' : 'listo';
    if (!ocupado && document.activeElement === detenerBtn) entrada.focus({ preventScroll: true });
    // «Enviar» se oculta mientras responde: el foco no cae en <body> (Escape dejaría de cerrar el panel)
    if (ocupado && document.activeElement === enviarBtn) log.focus({ preventScroll: true });
    enviarBtn.hidden = ocupado;
    detenerBtn.hidden = !ocupado;
    nuevaBtn.disabled = verHistBtn.disabled = ocupado;
    for (const b of log.querySelectorAll('.agente-reintentar, .agente-sugerencia')) b.disabled = ocupado;
    if (ocupado) log.setAttribute('aria-busy', 'true');
    else log.removeAttribute('aria-busy');
    actualizarPendientes();
  }

  async function correr(ruta, cuerpo, datos) {
    const t = { control: new AbortController(), inicio: false, fin: null, error: null, excepcion: null, hablar: false,
      sala: false, adelanto: null, ...datos };
    turno = t;
    adelantoVivo.textContent = '';
    nuevaRonda();
    ponerEstado();
    t.msj?.classList.add('trabajando'); // tres puntos al final mientras responde
    // Se lee en voz alta: las frases del servidor van al locutor, en el mensaje de este turno
    if (t.hablar) { locutor.callar(); msjHablado = t.msj || null; salaLee = t.sala === true; locutor.empezar(conv); }
    let terminado = false;
    const pedir = () => flujo(ruta, cuerpo, {
      signal: t.control.signal,
      alEvento: (ev) => { try { alEvento(ev, t); } catch (e) { console.error(e); } },
    });
    try {
      terminado = await pedir();
    } catch (e) {
      t.excepcion = e;
      // Recién detenido el turno anterior, el servidor tarda un momento en soltarlo: se intenta una vez más
      if (e instanceof ErrorApi && e.codigo === 'ocupada' && !t.inicio && Date.now() - detenidoEn < 6000) {
        await new Promise((listo) => setTimeout(listo, 1200));
        t.excepcion = null; // detenido durante la espera: termina como «Detuvo la respuesta»
        if (!t.control.signal.aborted) {
          try { terminado = await pedir(); } catch (e2) { t.excepcion = e2; }
        }
      }
    }
    vaciar();
    turno = null;
    apagarPildora();
    cerrarAdelanto(t);
    t.msj?.classList.remove('trabajando');
    ponerEstado();
    cerrarTurno(t, terminado);
    nuevaRonda();
    alFinal();
    // Lo que cambió del estado mientras respondía (Ajustes avisó, o se cambió de vista), ahora que terminó
    if (estadoPendiente) {
      estadoPendiente = false;
      aplicarEstado();
    }
  }

  /** Manda un mensaje: `t` y, en `fotos`, las fotos ya subidas que van con él (un mensaje puede ser solo
   * fotos). `reusar`: la burbuja de un mensaje que no llegó, que «Reintentar» vuelve a mandar. */
  async function enviar(t, { reusar = null, fotos: adjuntas = [] } = {}) {
    if (turno || cargando || !info?.disponible) return;
    t = t.trim();
    if (!t && !adjuntas.length) return;
    if (t.length > MAX_TEXTO) {
      nota(`El mensaje es demasiado largo: el máximo es ${num(MAX_TEXTO)} caracteres.`, 'alerta');
      return;
    }
    // Las fotos se van con el mensaje: dejan el cuadro de escribir (el turno las guarda para «Reintentar» y «Nueva
    // conversación»)
    soltarFotos(adjuntas);
    // Un mensaje enviado a mano mientras se oía: lo que se dictaba se descarta (si no, llegaría después como otra pregunta)
    if (!vozEntregando && vozActiva()) dictado.cancelar();
    if (historialAbierto) verHistorial(false);
    if (log.querySelector('.agente-bienvenida')) log.replaceChildren();
    let burbuja = reusar?.burbuja;
    if (burbuja?.isConnected) {
      burbuja.classList.remove('sin-enviar');
      burbuja.querySelector('.agente-sin-enviar')?.remove();
      reusar.msj.replaceChildren(quien('asistente', 'Asistente: '));
      actual = { el: reusar.msj };
      log.append(burbuja, reusar.msj); // al final, aunque después se hayan escrito otras cosas
    } else {
      burbuja = agregarUsuario(t, adjuntas);
      nuevoAsistente();
    }
    // Un recorrido que suena se pausa al terminar la frase: la sala no sigue oyendo mientras se pregunta otra cosa. Y la
    // respuesta anterior que se leía en voz alta se calla
    pausaPorMensaje();
    locutor.callar();
    // Con «Leer las respuestas en voz alta» encendido, o si la pregunta llegó por voz, la respuesta se oye. Si no, con
    // una presentación abierta con su «Voz» encendida, la sala oye (`salaOye`): solo la respuesta inmediata
    // (`voz_adelanto`; enviar suele ser un gesto: destraba el audio de la ventana)
    const leer = puedeHablar() && (hablar || vozEntregando) && !vozApagada();
    const sala = !leer && salaOye();
    if (leer || sala) vozHablada().gesto();
    // Lo pendiente que no se decidió queda sin aprobar: el servidor lo rechaza al recibir el mensaje (y lo avisa)
    const sinAprobar = pendientesSinEnviar();
    for (const x of sinAprobar) x.enviada = true;
    alFinal(true);
    // Las fotos van por sus ids de la bandeja (`adjuntos`, solo si hay): el servidor comprueba que sean de quien
    // escribe
    const ids = adjuntas.map((f) => f.id);
    const cuerpo = { conversacion: conv, texto: t, contexto: contexto({ voz: leer, vozAdelanto: sala }) };
    const datos = { tipo: 'mensaje', texto: t, burbuja, msj: actual.el, sinAprobar, hablar: leer || sala, sala };
    const conFotos = ids.length ? { adjuntos: ids } : {};
    await correr('/api/agente/mensajes', { ...cuerpo, ...conFotos }, { ...datos, fotos: adjuntas });
  }

  // ── Cómo terminó el turno ──
  function marcarInterrumpidas() {
    for (const c of chips.values()) {
      if (c.estado === 'inicio' || c.estado === 'aprobada') pintarChip(c, c.etiqueta, 'error', 'Interrumpida');
    }
  }

  /** El texto de un error de la API. `tipo` es lo que se mandó: un 'mensaje' o una 'confirmacion' (las decisiones). */
  function explicar(e, tipo = 'mensaje') {
    if (!(e instanceof ErrorApi)) return 'El asistente falló en el navegador. Intente de nuevo.';
    if (e.estado === 401) return 'La sesión terminó. Ingrese de nuevo para seguir con el asistente.';
    if (e.estado === 413) return 'El mensaje es demasiado largo.';
    if (e.estado === 0) return e.message;
    if (e.message && e.message !== 'Error inesperado') return e.message;
    // Un 422 de la validación (sin mensaje propio, una lista de errores): según lo que se mandó
    if (e.estado === 422 && tipo === 'confirmacion') {
      return 'El panel no aceptó sus decisiones. Para seguir, escriba otro mensaje: lo que espera su aprobación '
        + 'quedará sin aprobar.';
    }
    if (e.estado === 422) return `El mensaje no es válido: no puede ir vacío ni pasar de ${num(MAX_TEXTO)} caracteres.`;
    return `El panel no pudo atender al asistente (error ${e.estado}). Intente de nuevo en un momento.`;
  }

  /** Un error del turno con lo que se puede hacer: [[texto del botón, función]]. */
  function mostrarError(mensaje, acciones = [], dentro = null) {
    const caja = el('div', 'agente-error');
    caja.setAttribute('role', 'alert');
    const linea = el('p');
    linea.append(ico('alerta'), el('span', null, mensaje));
    caja.append(linea);
    if (acciones.length) {
      const fila = el('div', 'agente-error-acciones');
      for (const [etiqueta, fn] of acciones) {
        const b = el('button', 'btn chico agente-reintentar', etiqueta);
        b.type = 'button';
        b.addEventListener('click', () => conservarFoco(caja, () => { caja.remove(); fn(); }));
        fila.append(b);
      }
      caja.append(fila);
    }
    (dentro || enAsistente()).append(caja);
    aviseNovedad();
    return caja;
  }

  /** Las decisiones llegaron cuando eso ya no esperaba aprobación (`sin_pendientes`: se atendió en otra pestaña o
   * llegó otra propuesta) y el servidor no hizo nada con ellas: se vuelve a traer la conversación, que muestra lo que
   * espera su aprobación ahora, y se dice por qué cambió. */
  async function traerLoPendiente() {
    if (!conv || !(await abrirConversacion(conv, { silencioso: true }))) return;
    nota('Lo que decidió ya no estaba esperando su aprobación (se atendió en otra pestaña o llegó otra propuesta) y no '
      + 'se hizo nada con su decisión. Así está ahora la conversación.', 'alerta', { dentro: log });
    alFinal(true);
  }

  function cerrarTurno(t, terminado) {
    const codigoFinal = t.excepcion ? (t.excepcion instanceof ErrorApi ? t.excepcion.codigo : null) : t.error?.codigo;
    if (t.tipo === 'confirmacion' && codigoFinal === 'sin_pendientes') { traerLoPendiente(); return; }
    // Las fotos de un mensaje que llegó ya están en esa conversación: quitarlas después del cuadro no las borra de la
    // bandeja
    if (t.inicio) for (const f of t.fotos || []) f.enviada = true;
    const dentro = t.msj || actual?.el || null;
    const reintento = (reusar) => ['Reintentar', () => {
      entrada.focus({ preventScroll: true });
      enviar(t.texto, { reusar, fotos: t.fotos });
    }];
    // Si el mensaje no llegó a la conversación (un error antes del flujo) o quedó sin responder porque la conversación
    // ya era demasiado larga (`larga`, también a mitad del turno), la nueva lo trae escrito (y con sus fotos) para
    // enviarlo ahí
    const otra = (codigo) => ['Nueva conversación', () => {
      nuevaConversacion();
      const traer = t.tipo === 'mensaje' && (!t.inicio || codigo === 'larga');
      if (traer && !entrada.value.trim()) { entrada.value = t.texto; autoAltura(); }
      if (traer) devolverFotos(t.fotos);
    }];
    const releer = (codigo) => { if (RELEER_ESTADO.has(codigo)) releerEstado(); };
    const acciones = [];
    let mensaje = null;
    let duda = 'se cortó antes de confirmar el resultado; revise la vista'; // tarjeta aprobada sin respuesta final
    if (t.excepcion) {
      const e = t.excepcion;
      const codigo = e instanceof ErrorApi ? e.codigo : null;
      const reintentable = !SIN_REINTENTO.has(codigo) && ![404, 413, 422, 429].includes(e?.estado);
      mensaje = explicar(e, t.tipo);
      if (CON_NUEVA.has(codigo) || e?.estado === 404) acciones.push(otra(codigo));
      releer(codigo);
      if (t.tipo === 'mensaje' && !t.inicio) {
        // El servidor no recibió el mensaje: la burbuja queda marcada, «Reintentar» la reusa y lo pendiente sigue
        t.burbuja.classList.add('sin-enviar');
        t.burbuja.append(el('small', 'agente-sin-enviar', 'No se envió'));
        if (reintentable) acciones.unshift(reintento({ burbuja: t.burbuja, msj: t.msj }));
      } else if (t.tipo === 'mensaje' && reintentable) {
        acciones.unshift(reintento(null));
      } else if (t.tipo === 'confirmacion' && !t.inicio) {
        // Las decisiones no llegaron: las tarjetas quedan listas otra vez, con la misma decisión marcada
        for (const x of t.lote) { x.enviada = false; x.linea.textContent = ''; }
        if (reintentable) acciones.unshift(['Reintentar', () => enviarDecisiones(t.lote.filter((x) => !x.final))]);
      }
    } else if (!terminado) {
      nota('Detuvo la respuesta.', 'info', { dentro });
      duda = 'se detuvo antes de confirmar el resultado; revise la vista';
    } else if (t.error) {
      mensaje = t.error.mensaje;
      // Puede ofrecer las dos cosas (`llm_peticion`): repetir el mensaje o empezar otra conversación
      if (t.tipo === 'mensaje' && !SIN_REINTENTO.has(t.error.codigo)) acciones.push(reintento(null));
      if (CON_NUEVA.has(t.error.codigo)) acciones.push(otra(t.error.codigo));
      releer(t.error.codigo);
    } else if (!t.fin) {
      mensaje = FLUJO_CORTADO;
      if (t.tipo === 'mensaje') acciones.push(reintento(null));
    } else if (t.fin.motivo === 'pasos') {
      const caja = nota('El asistente llegó al tope de pasos de un turno.', 'info', { dentro });
      const b = el('button', 'btn chico agente-reintentar', 'Continuar');
      b.type = 'button';
      b.addEventListener('click', () => conservarFoco(b, () => { b.remove(); enviar('Continúa donde quedaste.'); }));
      caja?.append(b);
    }
    marcarInterrumpidas();
    // Una tarjeta enviada que no recibió su resultado no queda «guardando…» para siempre
    if (t.tipo === 'confirmacion') for (const x of t.lote) if (x.enviada && !x.final) estadoTarjeta(x, 'error', duda);
    // Lo pendiente que el mensaje dejaba sin aprobar y cuyo rechazo no llegó porque el turno no terminó bien (un error,
    // «Detener» o un corte) se puede decidir otra vez. Si el turno empezó, el servidor quizá ya lo quitó: al decidir lo
    // dice. Tras un turno completo, lo que no recibió su rechazo ya no estaba pendiente en el servidor
    if (t.tipo === 'mensaje' && !(terminado && !t.excepcion && !t.error && t.fin)) {
      for (const x of t.sinAprobar) {
        if (x.final || !x.enviada) continue;
        x.enviada = false;
        if (t.inicio) x.linea.textContent = 'Puede que ya no esté pendiente: su mensaje alcanzó a llegar.';
      }
    }
    actualizarPendientes();
    if (mensaje) mostrarError(mensaje, acciones, dentro);
  }

  // ── Contexto de la vista: se toma al enviar (las vistas cambian su URL con replaceState, sin avisar) ──
  /** El encuadre del mapa abierto, minimizado con encuadreMapa() (el centro solo de lejos y redondeado), o null. */
  function camara() {
    let s = null;
    try { s = estadoMapa(); } catch { s = null; }
    let c = s && typeof s === 'object' ? (s.camara && typeof s.camara === 'object' ? s.camara : s) : null;
    if ((c?.centro ?? c?.center) == null && rutaActual() === '/mapa' && window.__mapa) {
      try { c = { centro: window.__mapa.getCenter().toArray(), zoom: window.__mapa.getZoom() }; } catch { c = null; }
    }
    return encuadreMapa(c);
  }

  /** `voz`: la respuesta se va a leer en voz alta (el servidor arma sus frases y le pide al modelo frases cortas).
   * `vozAdelanto`: solo la respuesta inmediata (la sala oye la presentación): sus frases, y la respuesta sigue escrita. */
  function contexto({ voz = false, vozAdelanto = false } = {}) {
    const ruta = rutaActual();
    const m = /^\/(personas|reuniones)\/(\d{1,12})$/.exec(ruta);
    return {
      ruta: ruta.slice(0, 300),
      vista: document.querySelector('#nav a[aria-current="page"]')?.dataset.nav || null,
      persona_id: m?.[1] === 'personas' ? Number(m[2]) : null,
      reunion_id: m?.[1] === 'reuniones' ? Number(m[2]) : null,
      filtros: filtrosDe(location.search),
      mapa: camara(),
      presentacion: pasoPresentacion(),
      ...(voz ? { voz: true } : {}),
      ...(vozAdelanto ? { voz_adelanto: true } : {}),
    };
  }

  /** El capítulo y el paso de la presentación abierta (aquí o en el proyector), solo el id y el número: el servidor
   * los valida contra el guion y pone el nombre y el título. null si no hay una abierta. */
  function pasoPresentacion() {
    const e = estadoPresentacion();
    return e ? { capitulo: e.capitulo, paso: e.paso } : null;
  }

  // ── Bienvenida, explicación y tope de mensajes ──
  function pintarBienvenida() {
    limpiarConversacion();
    conv = null;
    titulo = '';
    fijarConversacion(null, '');
    const b = el('div', 'agente-bienvenida');
    const sello = el('span', 'agente-sello grande');
    sello.setAttribute('aria-hidden', 'true');
    sello.append(ico('agente'));
    const nombre = texto(sesion.nombre || '', 80).trim().split(/\s+/)[0];
    b.append(sello, el('p', 'agente-hola', nombre ? `Hola, ${nombre}.` : 'Hola.'));
    const partes = ['Pregúnteme por la base, el mapa, las reuniones o su trabajo.'];
    partes.push(info?.escritura ? 'Antes de guardar algo le muestro exactamente qué voy a cambiar, para que lo apruebe.'
      : 'En este panel solo consulto: no escribo en la base.');
    if (info?.mnemo.activo) partes.push('También tengo a mano su espacio de Mnemo.');
    b.append(el('p', 'agente-intro', partes.join(' ')));
    b.append(lineaContexto());
    const ss = sugerencias();
    if (ss) b.append(ss);
    log.append(b);
  }

  /** Lo que el asistente tiene a la vista, con las palabras del menú: la sección, la ficha o la reunión abierta y
   * cuántos filtros hay puestos (lo mismo que viaja en `contexto()` con cada mensaje). */
  function lineaContexto() {
    const c = contexto();
    const n = Object.keys(c.filtros || {}).filter((k) => !['orden', 'pagina', 'p', 'ids_total'].includes(k)).length;
    const donde = c.persona_id ? 'la ficha abierta' : c.reunion_id ? 'la reunión abierta' : NOMBRES_VISTA[c.vista] || null;
    const p = el('p', 'agente-contexto');
    if (!donde) { p.hidden = true; return p; }
    p.append(ico('mirar'), el('span', null, `Tengo a la vista ${donde}${n ? ` con ${n === 1 ? 'un filtro' : `${n} filtros`}` : ''}: puede preguntarme por lo que ve.`));
    return p;
  }

  /** Las sugerencias de la bienvenida (las manda el servidor): primero las propias de la sección abierta (o de la ficha
   * o la reunión), luego las del rol que van con ella y después las demás. null sin ninguna. */
  function sugerencias() {
    const c = contexto();
    const propias = info?.sugerenciasVista?.[c.persona_id ? 'ficha' : c.reunion_id ? 'reunion' : c.vista] || [];
    const delRol = info?.sugerencias || [];
    if (!propias.length && !delRol.length) return null;
    const afin = AFINES[c.vista] || null;
    const orden = [...new Set([...propias, ...(afin ? delRol.filter((s) => afin.test(s)) : []), ...delRol])]
      .slice(0, MAX_SUGERENCIAS);
    const ss = el('div', 'agente-sugerencias');
    ss.setAttribute('role', 'group');
    ss.setAttribute('aria-label', 'Sugerencias');
    for (const s of orden) {
      const btn = el('button', 'agente-sugerencia', s);
      btn.type = 'button';
      btn.disabled = !!turno;
      btn.addEventListener('click', () => conservarFoco(btn, () => enviar(s))); // la bienvenida se va al enviar
      ss.append(btn);
    }
    return ss;
  }

  /** Con la bienvenida a la vista, otra sección la pone al día: qué tiene a la vista y el orden de las sugerencias. No
   * toca la conversación ni el foco (salvo que estuviera en una sugerencia, que pasa a la conversación). */
  function refrescarBienvenida() {
    const b = log.querySelector('.agente-bienvenida');
    if (!b || turno) return;
    const foco = b.contains(document.activeElement);
    b.querySelector('.agente-contexto')?.replaceWith(lineaContexto());
    const nuevas = sugerencias();
    const viejas = b.querySelector('.agente-sugerencias');
    if (viejas && nuevas) viejas.replaceWith(nuevas);
    else if (viejas) viejas.remove();
    else if (nuevas) b.append(nuevas);
    if (foco && !b.contains(document.activeElement)) log.focus({ preventScroll: true });
  }

  // ── Al lado de la vista (pantallas anchas) ──
  const anchoLado = matchMedia(ANCHO_LADO);
  /** Muestra el botón si el panel cabe al lado (pantalla ancha, fuera de la presentación y del proyector, que ya le
   * hacen sitio) y pone o quita `data-agente-lado` en <html>: con él, agente.css deja el panel como una columna a la
   * derecha y le resta ese ancho a la vista. */
  function aplicarLado() {
    const raiz = document.documentElement;
    const cabe = anchoLado.matches && rutaActual() !== '/presentacion' && !('proyector' in raiz.dataset);
    ladoBtn.hidden = !cabe;
    ladoBtn.setAttribute('aria-pressed', String(alLado));
    const t = alLado ? 'Soltar el asistente: vuelve a flotar sobre la vista' : 'Fijar el asistente al lado de la vista';
    ladoBtn.title = alLado ? 'Soltar' : 'Fijar al lado';
    ladoBtn.setAttribute('aria-label', t);
    const antes = raiz.hasAttribute('data-agente-lado');
    const ahora = cabe && alLado && abierto;
    raiz.toggleAttribute('data-agente-lado', ahora);
    // La vista cambió de ancho: el mapa y las gráficas que miden su caja se enteran
    if (antes !== ahora) window.dispatchEvent(new Event('resize'));
  }

  /** Por qué no hay modelo, según la conexión con Mnemo: `caida`, `sin_modelo` (conectada sin permiso para usar sus
   * modelos), `no_ofrece` (conectada con un Mnemo que todavía no ofrece ese permiso), `otro` (conectada con ese
   * permiso: el servidor no la pudo usar) o `sin_conectar` (también si no se sabe). */
  function faltaDeModelo() {
    const c = info?.conexion;
    if (c?.estado === 'caida') return 'caida';
    if (c?.estado === 'conectada') return c.modelo ? 'otro' : c.ofreceModelo ? 'sin_modelo' : 'no_ofrece';
    return 'sin_conectar';
  }

  function pintarExplicacion() {
    const sinModelo = info?.motivo === 'sin_configurar';
    const falta = sinModelo ? faltaDeModelo() : null;
    const clave = sinModelo ? `sin_configurar:${falta}:${info?.conexion?.motivo || ''}` : info?.motivo || 'otro';
    if (log.dataset.explicacion === clave) return;
    limpiarConversacion();
    log.dataset.explicacion = clave;
    const subtitulos = { caida: 'Conexión caída', sin_modelo: 'Sin permiso para usar los modelos',
      no_ofrece: 'Mnemo sin actualizar', otro: 'Sin modelo' };
    sub.textContent = sub.title = !sinModelo ? 'Apagado para su rol' : subtitulos[falta] || 'Sin conectar';
    const b = el('div', 'agente-explicacion');
    // «Ajustes → Asistente» enlaza a Ajustes para el administrador (quien conecta); para los demás es solo texto
    const ajustes = () => {
      const d = info?.esAdmin ? destinoEnlace('/ajustes', op) : null;
      return d ? Object.assign(crearEnlace(d), { textContent: 'Ajustes → Asistente' }) : 'Ajustes → Asistente';
    };
    if (sinModelo && falta === 'caida') {
      b.append(el('h3', null, 'Se cortó la conexión con Mnemo'));
      const motivo = CAIDA_MNEMO[info.conexion.motivo];
      b.append(el('p', null, 'El asistente usa los modelos de la cuenta de Mnemo conectada al panel, y esa conexión dejó '
        + `de valer.${motivo ? ` ${motivo}` : ''}`));
      const p = el('p');
      p.append('El administrador la vuelve a conectar en ', ajustes(),
        ': inicia sesión en Mnemo y da permiso; no hay que copiar claves.');
      b.append(p);
    } else if (sinModelo && falta === 'sin_modelo') {
      // En Mnemo no quedó marcado ese permiso, o ese Mnemo todavía no lo ofrece: no se manda a marcar una casilla que
      // puede no estar
      b.append(el('h3', null, 'Mnemo está conectado sin permiso para usar sus modelos'));
      const p = el('p');
      p.append(info.esAdmin ? 'Vuelva a conectar en ' : 'El administrador tiene que volver a conectarlo en ', ajustes(),
        ', dejando marcado «Usar tus modelos de IA y tus créditos» en la página de permisos de Mnemo. Si Mnemo no muestra '
        + 'esa casilla, hay que actualizar Mnemo.');
      b.append(p);
    } else if (sinModelo && falta === 'no_ofrece') {
      b.append(el('h3', null, 'Mnemo todavía no ofrece sus modelos'));
      const p = el('p');
      p.append('El Mnemo conectado no tiene «Usar tus modelos de IA y tus créditos»: hay que actualizar Mnemo y '
        + `${info.esAdmin ? 'volver a conectar' : 'que el administrador vuelva a conectar'} en `, ajustes(), '.');
      b.append(p);
    } else if (sinModelo && falta === 'otro') {
      b.append(el('h3', null, 'El asistente no tiene un modelo que usar'));
      const p = el('p');
      p.append('Mnemo figura conectado, pero el asistente no pudo usar sus modelos. ',
        info.esAdmin ? 'Revise la conexión en ' : 'El administrador la revisa en ', ajustes(), '.');
      b.append(p);
    } else if (sinModelo && info.esAdmin) {
      b.append(el('h3', null, 'El asistente no está conectado'));
      const p = el('p');
      p.append('El asistente usa los modelos de su cuenta de Mnemo. El administrador lo conecta en ', ajustes(),
        ': inicia sesión en Mnemo y da permiso; no hay que copiar claves.');
      b.append(p);
    } else if (sinModelo) {
      b.append(el('h3', null, 'El asistente no está conectado'));
      b.append(el('p', null, 'El asistente usa los modelos de la cuenta de Mnemo que conecta el administrador, y ahora '
        + 'no tiene esa conexión. Avísele: la hace en Ajustes → Asistente.'));
    } else {
      b.append(el('h3', null, 'El asistente está apagado para su rol'));
      const p = el('p');
      const enlace = destinoEnlace('/ajustes', op);
      p.append('Puede encenderlo para cada rol en ');
      if (enlace) p.append(Object.assign(crearEnlace(enlace), { textContent: 'Ajustes' }));
      else p.append('Ajustes');
      p.append(', en la sección del asistente.');
      b.append(p);
    }
    log.append(b);
    form.hidden = true;
  }

  function pintarRestantes() {
    const { usados, maximo } = info?.limite || {};
    if (!info?.disponible || usados == null || !maximo) { restantes.textContent = ''; return; }
    const quedan = Math.max(0, maximo - usados);
    restantes.textContent = quedan === 0 ? 'Llegó al tope de mensajes de hoy'
      : quedan === 1 ? 'Le queda 1 mensaje hoy' : `Le quedan ${num(quedan)} mensajes hoy`;
    restantes.classList.toggle('poco', quedan <= Math.max(3, Math.round(maximo * 0.1)));
  }

  // ── Conversaciones anteriores ──
  function nuevaConversacion() {
    if (turno) return;
    if (historialAbierto) verHistorial(false);
    pintarBienvenida();
    entrada.focus({ preventScroll: true });
  }

  async function verHistorial(si) {
    if (si && vozOyendo()) dictado.cancelar();   // el cuadro de escribir se oculta: no se sigue oyendo
    historialAbierto = si;
    historial.hidden = !si;
    cuerpo.hidden = si;
    form.hidden = si || !info?.disponible;
    bajarBtn.hidden = true;
    verHistBtn.setAttribute('aria-expanded', String(si));
    if (!si) { alFinal(true); return; }
    listaHist.replaceChildren(el('li', 'agente-cargando', 'Cargando…'));
    let d;
    try {
      d = await api.get('/api/agente/conversaciones');
    } catch (e) {
      if (!historialAbierto) return;
      const li = el('li', 'agente-vacio');
      li.append(el('span', null, explicar(e)));
      const b = el('button', 'btn chico', 'Reintentar');
      b.type = 'button';
      b.addEventListener('click', () => verHistorial(true));
      li.append(b);
      listaHist.replaceChildren(li);
      return;
    }
    if (!historialAbierto) return;
    const filas = (Array.isArray(d?.conversaciones) ? d.conversaciones : [])
      .filter((c) => c && Number.isInteger(c.id) && c.id > 0).slice(0, 50);
    listaHist.replaceChildren(...(filas.length ? filas.map(filaHistorial) : [sinConversaciones()]));
    (listaHist.querySelector('button') || volverBtn).focus({ preventScroll: true });
  }

  const sinConversaciones = () => el('li', 'agente-vacio', 'Todavía no tiene conversaciones con el asistente.');

  function filaHistorial(c) {
    const li = el('li', 'agente-item');
    if (c.id === conv) li.dataset.actual = '';
    const abrirB = el('button', 'agente-abrir');
    abrirB.type = 'button';
    const t = texto(c.titulo, 120) || 'Conversación';
    abrirB.append(el('b', null, t));
    const meta = el('small', null, c.actualizada ? fecha(texto(c.actualizada, 40), true) : '');
    if (c.pendiente) meta.append(el('span', 'chip ambar', 'Espera aprobación'));
    abrirB.append(meta);
    abrirB.addEventListener('click', () => abrirConversacion(c.id));
    const borrar = el('button', 'btn fantasma chico agente-icono agente-borrar');
    borrar.type = 'button';
    borrar.setAttribute('aria-label', `Borrar la conversación «${t}»`);
    borrar.title = 'Borrar';
    borrar.append(ico('basura'));
    borrar.addEventListener('click', () => borrarConversacion(c.id, li));
    li.append(abrirB, borrar);
    return li;
  }

  async function borrarConversacion(id, li) {
    const si = await preguntar('¿Borrar esta conversación? Se borra con sus mensajes y no se puede deshacer.',
      { si: 'Borrar', peligro: true });
    if (!si) return;
    try {
      await api.del(`/api/agente/conversaciones/${id}`);
    } catch (e) {
      if (!(e instanceof ErrorApi && e.estado === 404)) {
        li.querySelector('.agente-error-fila')?.remove();
        li.append(el('small', 'agente-error-fila', explicar(e)));
        return;
      }
    }
    li.remove();
    if (!listaHist.children.length) listaHist.append(sinConversaciones());
    if (id === conv) { pintarBienvenida(); guardar(); }
    (listaHist.querySelector('button') || volverBtn).focus({ preventScroll: true });
  }

  /** Trae y pinta la conversación `id`. true si quedó pintada (no si falló o mientras tanto se pidió otra). */
  async function abrirConversacion(id, { silencioso = false } = {}) {
    if (turno || cargando) return false;
    if (historialAbierto) verHistorial(false);
    limpiarConversacion();
    log.append(el('p', 'agente-cargando', 'Cargando la conversación…'));
    const esta = vez;
    let d;
    cargando = true;
    try {
      d = await api.get(`/api/agente/conversaciones/${id}`);
    } catch (e) {
      if (esta !== vez) return false; // mientras tanto se pidió otra (o una nueva)
      cargando = false;
      if (e instanceof ErrorApi && e.estado === 404) {
        pintarBienvenida();
        if (!silencioso) nota('Esa conversación ya no existe: se borró o venció.', 'info', { dentro: log });
        return false;
      }
      limpiarConversacion();
      conv = id;
      const acciones = [['Reintentar', () => abrirConversacion(id)], ['Nueva conversación', () => nuevaConversacion()]];
      mostrarError(explicar(e), acciones, log);
      return false;
    }
    if (esta !== vez) return false;
    cargando = false;
    pintarConversacion(d);
    if (!silencioso) entrada.focus({ preventScroll: true });
    return true;
  }

  function pintarConversacion(d) {
    limpiarConversacion();
    fijarConversacion(Number.isInteger(d?.id) ? d.id : null, d?.titulo);
    for (const m of Array.isArray(d?.mensajes) ? d.mensajes : []) {
      // las fotos de un mensaje (`adjuntos`, solo si llevaba): el chip, sin las imágenes (no vuelven al navegador)
      const conFotos = m?.rol === 'usuario' && Array.isArray(m.adjuntos) ? Math.min(m.adjuntos.length, 20) : 0;
      if (m?.rol === 'usuario' && (texto(m.texto) || conFotos)) { agregarUsuario(texto(m.texto), conFotos); continue; }
      if (m?.rol !== 'asistente' || !Array.isArray(m.partes)) continue;
      const msj = nuevoAsistente().el;
      for (const p of m.partes) {
        if (!p || typeof p !== 'object') continue;
        if (p.tipo === 'adelanto' && texto(p.texto, MAX_ADELANTO)) {
          // la respuesta inmediata de ese turno, arriba de su respuesta
          if (!msj.querySelector(':scope > .agente-adelanto')) bloqueAdelanto(msj, { listo: true }).nodo.appendData(texto(p.texto, MAX_ADELANTO));
        } else if (p.tipo === 'texto' && texto(p.texto, 100000)) {
          const pt = parte('texto');
          pt.fuente += texto(p.texto, 100000);
          sucias.add(pt);
        } else if (p.tipo === 'progreso' && texto(p.texto)) {
          parte('progreso').nodo.appendData(texto(p.texto));
        } else if (p.tipo === 'herramienta') {
          alHerramienta({ ...p, estado: ESTADOS.has(p.estado) && p.estado !== 'inicio' ? p.estado : 'error' });
          // el gráfico que mostró (la analítica), debajo de su chip como en vivo
          if (p.grafico) grafico(p.grafico, chips.get(texto(p.id, 100)));
        } else if (p.tipo === 'aviso') {
          nota(texto(p.texto, 600), p.nivel === 'alerta' ? 'alerta' : 'info');
        }
      }
    }
    for (const p of Array.isArray(d?.pendientes) ? d.pendientes : []) if (p && typeof p === 'object') alConfirmar(p);
    nuevaRonda();
    vaciar();
    alFinal(true);
    if (!log.children.length) pintarBienvenida();
  }

  // ── Preguntas por voz (dictado.js) ──
  // Un toque al micrófono empieza a oír y otro termina (también termina sola cuando la persona deja de hablar); Escape
  // o «Cancelar» lo descartan. Lo transcrito entra al cuadro y, si estaba vacío, se envía solo: así no hace falta
  // escribir. Si ya había algo escrito, o hay acciones esperando aprobación, se agrega y no se envía (Enter lo manda).
  // Salir de la página (o dejar oculta la pestaña que graba para el panel) cancela. Mientras se oye, el plan que suena
  // se pausa (`pausaPorVoz`), para que la narración no entre al micrófono. Todo llega como texto (`value`, textContent).
  const soporteVoz = soporteDeDictado(window);
  let seguirPlan = null;      // continúa el plan que se pausó para oír
  let vozEnviada = false;     // la última pregunta dictada se envió sola
  let vozEntregando = false;  // se está enviando lo dictado (ese envío no cancela el dictado que lo trajo)
  let vozReloj = 0;           // quita de la vista un error del micrófono
  let vozDicho = '';          // lo último que se anunció (aria-live): no se repite en cada medida del nivel
  const dictado = crearDictado({ ventana: window, servidor: () => info?.dictado === true, transcribir: transcribirVoz,
    alEstado: pintarVoz, alTexto: textoDeVoz });
  const vozActiva = () => ['pidiendo', 'escuchando', 'transcribiendo'].includes(dictado.estado().estado);
  function vozOyendo() {
    const e = dictado.estado().estado;
    return e === 'pidiendo' || e === 'escuchando';
  }

  /** El micrófono se ofrece si este navegador puede reconocer la voz o, al menos, grabarla para que el panel la
   * transcriba por Mnemo. */
  function aplicarVoz() {
    const puede = !!info?.disponible && (soporteVoz.reconocer || (soporteVoz.grabar && info.dictado));
    // Si se oculta con el foco puesto, el foco pasa a la conversación (en <body>, Escape ya no cerraría el panel)
    const tenia = document.activeElement === vozBtn;
    vozBtn.hidden = !puede;
    if (!vozOyendo()) nombrarVoz('Preguntar por voz');
    if (!puede && tenia && abierto) log.focus({ preventScroll: true });
    entrada.placeholder = puede ? 'Escriba o dicte su pregunta…' : 'Escriba su pregunta…';
    if (ayuda) ayuda.textContent = `Enter envía · Mayús+Enter, otra línea${puede ? ' · el micrófono, por voz' : ''}`;
    if (!puede && vozActiva()) dictado.cancelar();
  }

  /** El nombre del micrófono (title y aria-label). Si la voz no la va a transcribir el panel (no puede, o este navegador
   * no graba), lo dice antes de que la persona dé el permiso: va al servicio de voz del navegador. */
  function nombrarVoz(base) {
    const n = soporteVoz.grabar && info?.dictado === true ? base : `${base} (la transcribe el servicio de voz del navegador)`;
    vozBtn.title = n;
    vozBtn.setAttribute('aria-label', n);
  }

  /** El audio grabado, al panel (que se lo pide a Mnemo): el texto. El cuerpo es el audio tal cual, con su tipo.
   * `signal` (de dictado.js) corta la subida si la persona cancela. */
  async function transcribirVoz(blob, { signal = null } = {}) {
    try {
      const tipo = texto(blob?.type, 60).split(';')[0].trim() || 'audio/webm';
      const d = await api.subir('/api/agente/transcribir', blob, { cabeceras: { 'Content-Type': tipo }, timeout: ESPERA_VOZ_MS, signal });
      return texto(d?.texto, MAX_TEXTO);
    } catch (e) {
      if (!(e instanceof ErrorApi)) throw e;
      // El panel no puede transcribir por Mnemo: de aquí en adelante, el reconocimiento del navegador (hasta que el
      // estado del panel diga otra cosa)
      if (e.estado === 409 && e.codigo === 'sin_transcriptor' && info) info.dictado = false;
      throw Object.assign(new Error('transcribir'), { codigo: e.codigo, estado: e.estado, mensaje: explicarVoz(e) });
    }
  }

  function explicarVoz(e) {
    if (e.estado === 0) return 'Sin conexión: no se pudo transcribir. Intente de nuevo o escriba su pregunta.';
    if (e.estado === 401) return 'La sesión terminó. Ingrese de nuevo y repita su pregunta.';
    if (e.estado === 413) return 'La grabación es demasiado grande. Haga una pregunta más corta.';
    return e.message && e.message !== 'Error inesperado' ? texto(e.message, 300) : '';
  }

  /** Lo transcrito: al cuadro de escribir. Con el cuadro vacío se envía solo (si ahora no se puede, queda escrito). */
  function textoDeVoz(t) {
    const habia = entrada.value.trim();
    entrada.value = (habia ? `${entrada.value.replace(/\s+$/, '')} ${t}` : t).slice(0, MAX_TEXTO);
    autoAltura();
    // Con acciones esperando aprobación no se envía solo (las dejaría sin aprobar): queda en el cuadro, con la nota
    // que lo explica, y Enter lo manda
    vozEnviada = !habia && !turno && !cargando && !!info?.disponible && pendientesSinEnviar().length === 0;
    if (vozEnviada) {
      vozEntregando = true;
      try { enviarDelCompositor(); } finally { vozEntregando = false; }
    } else if (abierto && !esMovil()) entrada.focus({ preventScroll: true });   // en el celular abriría el teclado
  }

  function pintarVoz(e) {
    const oyendo = e.estado === 'pidiendo' || e.estado === 'escuchando';
    const activa = oyendo || e.estado === 'transcribiendo';
    if (oyendo) locutor.callar();   // la respuesta que se leía no entra al micrófono
    vozBtn.setAttribute('aria-pressed', oyendo ? 'true' : 'false');
    vozBtn.dataset.estado = e.estado;
    if (oyendo) { vozBtn.title = 'Terminar de hablar'; vozBtn.setAttribute('aria-label', 'Terminar de hablar'); } else nombrarVoz('Preguntar por voz');
    if (e.estado === 'transcribiendo') vozBtn.setAttribute('aria-disabled', 'true');
    else vozBtn.removeAttribute('aria-disabled');
    form.style.setProperty('--voz-nivel', (e.estado === 'escuchando' && Number.isFinite(e.nivel) ? e.nivel : 0).toFixed(2));
    const linea = textoDeEstado(e);
    vozEstado.hidden = !linea;
    vozEstado.dataset.estado = e.estado;
    if (vozTexto.textContent !== linea) vozTexto.textContent = linea;
    const parcial = e.estado === 'escuchando' ? texto(e.parcial, 300) : '';
    vozParcial.hidden = !parcial;
    if (vozParcial.textContent !== parcial) vozParcial.textContent = parcial;
    vozCancelar.hidden = !activa;
    // Para los lectores de pantalla: solo lo que cambia (escuchando, transcribiendo, un error), una vez
    const dicho = e.estado === 'escuchando' ? 'Escuchando' : e.estado === 'pidiendo' ? '' : linea;
    if (dicho !== vozDicho) vozDicho = vozVivo.textContent = dicho;
    clearTimeout(vozReloj);
    if (e.estado === 'inactivo' || e.estado === 'error') {
      // Se dejó de oír: lo que se pausó para oír continúa (el plan del chat, solo si la pregunta no se envió)
      const seguir = seguirPlan;
      seguirPlan = null;
      try { seguir?.(vozEnviada); } catch (x) { console.error(x); }
      vozEnviada = false;
      aplicarVoz();   // el panel pudo decir que no transcribe: sin reconocimiento en el navegador, el micrófono se va
    }
    if (e.estado === 'error') {
      vozReloj = setTimeout(() => { if (dictado.estado().estado === 'error') dictado.cancelar(); }, AVISO_VOZ_MS);
    }
  }

  vozBtn.addEventListener('click', () => {
    // Tocar el micrófono corta la respuesta que se está leyendo (en el acto, antes del permiso del micrófono). Y como la
    // respuesta a una pregunta por voz se oye, el toque destraba el audio de la ventana (Safari lo pide en el gesto)
    locutor.callar();
    if (puedeHablar()) vozHablada().gesto();
    const e = dictado.estado().estado;
    if (e === 'transcribiendo') return;
    if (e === 'pidiendo' || e === 'escuchando') { dictado.terminar(); return; }
    if (dictado.empezar()) seguirPlan = pausaPorVoz();
  });
  // «Cancelar» se oculta al cancelar: el foco pasa al micrófono (en <body>, Escape ya no cerraría el panel)
  vozCancelar.addEventListener('click', () => { dictado.cancelar(); vozBtn.focus({ preventScroll: true }); });
  // La página se va mientras se oye o se transcribe (recargar, cerrar la pestaña, seguir un enlace): se cancela, y lo
  // que se pausó para oír continúa (el «continuar» va con `keepalive`); si no, la sala quedaba en pausa para siempre.
  // Y la pestaña que queda oculta mientras se graba para el panel también: si no, seguía grabando hasta el silencio o
  // el minuto y lo enviaba solo. (El reconocimiento del navegador lo corta el navegador; y en el celular, su ventana
  // del permiso no debe cancelarlo: solo cuenta `escuchando` con la vía del panel)
  window.addEventListener('pagehide', () => { if (vozActiva()) dictado.cancelar(); });
  window.addEventListener('pagehide', () => locutor.callar());   // y lo que se leía en voz alta se calla
  document.addEventListener('visibilitychange', () => {
    const e = dictado.estado();
    if (document.hidden && e.estado === 'escuchando' && e.via === 'servidor') dictado.cancelar();
  });

  // ── Fotos adjuntas (planillas o cualquier otra imagen): la bandeja del cuadro de escribir ──
  // «Tomar foto» abre la cámara del teléfono (capture="environment"); «Elegir de la galería», varias a la vez. Cada
  // foto se prepara (de a una), se sube (de a una) y queda «Subida · leyendo…»: la bandeja del panel la empieza a leer
  // de fondo mientras se escribe. Se puede girar (se sube otra vez y la anterior se borra) y quitar (se borra de la
  // bandeja si no llegó en un mensaje). Nada de las fotos va al almacenamiento del navegador.
  const soporteFotos = typeof globalThis.createImageBitmap === 'function' && typeof HTMLCanvasElement === 'function'
    && typeof HTMLCanvasElement.prototype.toBlob === 'function';
  /** ¿Se ofrecen? El asistente disponible, `adjuntos` en el estado (el rol sube fotos) y un navegador que
   * las prepara. */
  const puedeFotos = () => !!info?.disponible && !!info.adjuntos && soporteFotos;
  const fotoEnCurso = (f) => f.estado === 'preparando' || f.estado === 'subiendo';
  const decirFotos = (t) => { if (estadoFotos.textContent !== t) estadoFotos.textContent = t; };
  const borrarDeLaBandeja = (id) => { api.del(rutaFoto(id)).catch(() => {}); }; // si falla, vence sola

  function aplicarFotos() {
    const puede = puedeFotos();
    const tenia = document.activeElement === adjuntarBtn;
    adjuntarBtn.hidden = !puede;
    if (!puede && !fotos.length) bandejaAbierta = false;
    pintarBandeja();
    if (!puede && tenia && abierto) log.focus({ preventScroll: true });
  }

  /** La bandeja a la vista (abierta con el botón de la cámara; siempre, si quedaron fotos y ya no se ofrece) y el botón
   * con cuántas fotos lleva el mensaje. */
  function pintarBandeja() {
    const puede = puedeFotos();
    const max = info?.adjuntos?.maxPorMensaje ?? 0;
    const visible = fotos.length ? bandejaAbierta || !puede : bandejaAbierta && puede;
    bandeja.hidden = !visible;
    adjuntarBtn.setAttribute('aria-expanded', String(visible));
    adjuntarN.hidden = !fotos.length;
    adjuntarN.textContent = fotos.length ? String(fotos.length) : '';
    const nombre = !fotos.length ? 'Adjuntar fotos'
      : `Fotos: ${fotos.length === 1 ? '1 adjunta' : `${fotos.length} adjuntas`}`;
    adjuntarBtn.title = nombre;
    adjuntarBtn.setAttribute('aria-label', nombre);
    const lleno = !puede || fotos.length >= max;
    fotoCamaraBtn.disabled = fotoGaleriaBtn.disabled = lleno;
    fotoGaleriaBtn.title = lleno && puede ? `Como mucho ${max} fotos por mensaje` : `Hasta ${max} fotos por mensaje`;
    fotoCamaraBtn.title = lleno && puede ? `Como mucho ${max} fotos por mensaje` : 'Abre la cámara del teléfono';
  }

  /** Abre la bandeja con un aviso (por qué no se envió todavía, cuántas fotos entraron…). */
  function mostrarBandeja(t) {
    bandejaAbierta = true;
    pintarBandeja();
    decirFotos(t);
  }

  function botonFoto(nombreIcono, nombre, clase) {
    const b = el('button', `btn fantasma chico agente-icono ${clase}`);
    b.type = 'button';
    b.append(ico(nombreIcono));
    b.title = nombre;
    b.setAttribute('aria-label', nombre);
    return b;
  }

  /** Los nodos de una foto en la bandeja: la miniatura (un canvas), su estado, sus avisos y sus botones. */
  function crearItem(f) {
    const li = el('li', 'agente-foto');
    const mini = document.createElement('canvas');
    mini.className = 'agente-foto-mini';
    mini.setAttribute('role', 'img');
    const dpr = Math.min(3, Math.max(1, globalThis.devicePixelRatio || 1));
    mini.width = Math.round(MINIATURA.ancho * dpr);
    mini.height = Math.round(MINIATURA.alto * dpr);
    const caja = el('div', 'agente-foto-texto');
    const titulo = el('b');
    const estado = el('span', 'agente-foto-estado');
    const avisos = el('span', 'agente-foto-avisos');
    caja.append(titulo, estado, avisos);
    const botones = el('div', 'agente-foto-botones');
    const reintentar = el('button', 'btn chico agente-foto-reintentar', 'Reintentar');
    reintentar.type = 'button';
    const girar = botonFoto('girar', 'Girar', 'agente-foto-girar');
    const quitar = botonFoto('cerrar', 'Quitar', 'agente-foto-quitar');
    botones.append(reintentar, girar, quitar);
    li.append(mini, caja, botones);
    reintentar.addEventListener('click', () => { if (f.estado === 'error' && f.reintentar && f.blob) subir(f); });
    girar.addEventListener('click', () => girarFoto(f));
    quitar.addEventListener('click', () => quitarFoto(f));
    return { li, mini, titulo, estado, avisos, reintentar, girar, quitar };
  }

  function pintarFoto(f) {
    const i = fotos.indexOf(f) + 1;
    if (!i) return;
    const it = f.item;
    it.li.dataset.estado = f.estado;
    it.titulo.textContent = `Foto ${i}`;
    it.mini.setAttribute('aria-label', `Foto ${i}`);
    const linea = {
      preparando: f.blob ? 'Girando…' : 'Preparando…',
      subiendo: 'Subiendo…',
      lista: f.lectura === 'leyendo' ? 'Subida · el panel la está leyendo…' : 'Subida',
      error: f.error || 'No se pudo subir.',
    }[f.estado];
    it.estado.replaceChildren(...(fotoEnCurso(f) ? [el('span', 'agente-giro')] : []), el('span', null, linea));
    it.avisos.textContent = f.avisos.map((k) => AVISOS_FOTO[k]).filter(Boolean).join(' ');
    it.avisos.hidden = !f.avisos.length;
    it.reintentar.hidden = !(f.estado === 'error' && f.reintentar && f.blob);
    it.reintentar.setAttribute('aria-label', `Reintentar la subida de la foto ${i}`);
    it.girar.disabled = fotoEnCurso(f) || !f.blob;
    it.girar.setAttribute('aria-label', `Girar la foto ${i} a la derecha`);
    it.girar.title = 'Girar a la derecha';
    it.quitar.setAttribute('aria-label', `Quitar la foto ${i}`);
  }

  /** Las fotos que eligió la persona (de la cámara o de la galería): entran las que caben en el mensaje, se preparan de
   * a una y cada una se sube en cuanto está lista. */
  function agregarFotos(archivos) {
    const lim = info?.adjuntos;
    if (!puedeFotos() || !lim || !archivos.length) return;
    const entran = archivos.slice(0, Math.max(0, lim.maxPorMensaje - fotos.length));
    for (const archivo of entran) {
      const f = { estado: 'preparando', lim, blob: null, ancho: 0, alto: 0, avisos: [], id: null, lectura: null,
        error: null, reintentar: false, enviada: false, quitada: false, control: null, item: null };
      f.item = crearItem(f);
      fotos.push(f);
      listaFotos.append(f.item.li);
      pintarFoto(f);
      colaPreparar = colaPreparar.then(() => preparar(f, archivo));
    }
    const sobran = archivos.length - entran.length;
    const cuantas = entran.length ? `Se agrega${entran.length === 1 ? '' : 'n'} ${entran.length}: ` : '';
    mostrarBandeja(sobran ? `${cuantas}como mucho van ${lim.maxPorMensaje} fotos en un mensaje.` : '');
  }

  async function preparar(f, archivo) {
    if (f.quitada) return;
    try {
      const r = await prepararImagen(archivo, f.lim, f.item.mini);
      if (f.quitada) return;
      Object.assign(f, { blob: r.blob, ancho: r.ancho, alto: r.alto, avisos: r.avisos });
    } catch (e) {
      if (f.quitada) return;
      Object.assign(f, { estado: 'error', error: e?.mensajeFoto || 'No se pudo preparar la foto.', reintentar: false });
      pintarFoto(f);
      revisarEnvio();
      return;
    }
    subir(f);
  }

  /** Pone la foto en la cola de subida (una a la vez). */
  function subir(f) {
    Object.assign(f, { estado: 'subiendo', error: null, reintentar: false });
    pintarFoto(f);
    colaSubir = colaSubir.then(() => subirAhora(f));
  }

  async function subirAhora(f) {
    if (f.quitada) return;
    f.control = new AbortController();
    try {
      const d = await api.subir(RUTA_FOTOS, f.blob, { cabeceras: { 'Content-Type': 'image/jpeg' },
        timeout: ESPERA_FOTO_MS, signal: f.control.signal });
      const id = typeof d?.id === 'string' && ID_FOTO.test(d.id) ? d.id : null;
      if (!id) throw errorFoto('El panel respondió algo inesperado al recibir la foto. Reintente.');
      // `repetida`: la bandeja ya tenía esa foto de esta persona (elegida otra vez, de otro mensaje o subida en
      // Importar y exportar, quizá corregida o cargada en parte). No es de esta subida: el cuadro nunca la borra (como
      // una que ya llegó en un mensaje) y, si ya va en este mensaje, la copia sobra
      const repetida = d.repetida === true;
      if (f.quitada) { if (!repetida) borrarDeLaBandeja(id); return; } // se quitó mientras subía
      Object.assign(f, { estado: 'lista', id, lectura: texto(d.estado, 20) || null, enviada: repetida });
      if (repetida && fotos.some((o) => o !== f && o.id === id)) {
        const esperaba = enviarAlSubir;
        quitarFoto(f);   // (si el envío esperaba esta subida, sale ahora y su aviso manda)
        if (!esperaba || enviarAlSubir) decirFotos('Esa foto ya estaba adjunta.');
        return;
      }
    } catch (e) {
      if (f.quitada) return;
      const [mensaje, reintentar] = explicarFoto(e);
      Object.assign(f, { estado: 'error', error: mensaje, reintentar });
      bandejaAbierta = true;
      if (e instanceof ErrorApi && FOTOS_APAGADAS.has(e.codigo)) releerEstado();
    } finally {
      f.control = null;
    }
    pintarFoto(f);
    pintarBandeja();
    revisarEnvio();
  }

  /** Por qué no subió una foto, y si vale la pena reintentar: [texto, reintentar]. */
  function explicarFoto(e) {
    if (!(e instanceof ErrorApi)) {
      return [e?.mensajeFoto || 'La foto no subió por un error del navegador. Reintente.', true];
    }
    if (e.estado === 0) return ['Sin conexión: la foto no subió. Reintente cuando haya señal.', true];
    if (e.estado === 401) return ['La sesión terminó: ingrese de nuevo y reintente.', true];
    if (e.estado === 413) return ['La foto pesa demasiado para el panel.', false];
    const propio = e.message && e.message !== 'Error inesperado' ? texto(e.message, 300) : '';
    if (e.estado === 409) return [propio || 'Esa foto ya se cargó.', false];
    if (e.estado === 429) return [propio || 'Subió muchas fotos seguidas: espere un rato y reintente.', true];
    if ([403, 404, 415, 422].includes(e.estado)) return [propio || 'El panel no aceptó la foto.', false];
    return [propio || `El panel no pudo recibir la foto (error ${e.estado}). Reintente en un momento.`, true];
  }

  /** Gira la foto 90° a la derecha. Ya subida, se sube la girada y la anterior se borra de la bandeja (si no llegó en
   * un mensaje). */
  function girarFoto(f) {
    if (fotoEnCurso(f) || !f.blob || f.quitada) return;
    const antes = { estado: f.estado, error: f.error, reintentar: f.reintentar };
    Object.assign(f, { estado: 'preparando', error: null });
    pintarFoto(f);
    colaPreparar = colaPreparar.then(async () => {
      if (f.quitada) return;
      let r;
      try {
        r = await girarImagen(f.blob, info?.adjuntos || f.lim, f.item.mini);
      } catch {
        if (f.quitada) return;
        Object.assign(f, antes);
        decirFotos('No se pudo girar la foto: sigue como estaba.');
        pintarFoto(f);
        revisarEnvio();
        return;
      }
      if (f.quitada) return;
      if (f.id && !f.enviada) borrarDeLaBandeja(f.id);
      Object.assign(f, { blob: r.blob, ancho: r.ancho, alto: r.alto, id: null, lectura: null, enviada: false });
      subir(f);
    });
  }

  function quitarFoto(f) {
    const i = fotos.indexOf(f);
    if (i < 0) return;
    const tenia = f.item.li.contains(document.activeElement);
    f.quitada = true;
    f.control?.abort();
    fotos.splice(i, 1);
    f.item.li.remove();
    if (f.id && !f.enviada) borrarDeLaBandeja(f.id);
    f.blob = null;
    fotos.forEach(pintarFoto);
    pintarBandeja();
    decirFotos(`Se quitó la foto ${i + 1}.`);
    if (tenia) {
      const sigue = fotos[Math.min(i, fotos.length - 1)]?.item.quitar;
      (sigue || (fotoCamaraBtn.disabled || bandeja.hidden ? entrada : fotoCamaraBtn)).focus({ preventScroll: true });
    }
    revisarEnvio();
  }

  /** Se pidió enviar mientras subían fotos: sale cuando terminan todas; si una falló, no (se dice por qué). */
  function revisarEnvio() {
    if (!enviarAlSubir) return;
    if (fotos.some((f) => f.estado === 'error')) {
      enviarAlSubir = null;
      mostrarBandeja('Una foto no subió: reinténtela o quítela, y vuelva a enviar.');
      return;
    }
    if (fotos.some(fotoEnCurso)) return;
    const { voz } = enviarAlSubir;
    enviarAlSubir = null;
    // Mientras tanto empezó otro turno (una sugerencia, «Continuar») o se está trayendo una conversación: no se pisa
    if (turno || cargando) {
      decirFotos('Las fotos ya subieron: envíe el mensaje cuando termine la respuesta.');
      return;
    }
    vozEntregando = voz;  // una pregunta dictada sigue siendo dictada (su respuesta se oye)
    try { enviarDelCompositor(); } finally { vozEntregando = false; }
  }

  /** Las fotos que salen con un mensaje dejan la bandeja (siguen en el turno). Si el foco estaba en ella (un envío que
   * esperaba la subida), pasa a la conversación: en <body>, Escape ya no cerraría el panel. */
  function soltarFotos(lista) {
    const tenia = bandeja.contains(document.activeElement);
    let alguna = false;
    for (const f of lista) {
      const i = fotos.indexOf(f);
      if (i < 0) continue;
      fotos.splice(i, 1);
      f.item.li.remove();
      alguna = true;
    }
    if (!alguna) return;
    bandejaAbierta = false;
    enviarAlSubir = null;
    decirFotos('');
    pintarBandeja();
    if (tenia && abierto) log.focus({ preventScroll: true });
  }

  /** «Nueva conversación» trae de vuelta las fotos del mensaje que no llegó, ya subidas, para mandarlas ahí. */
  function devolverFotos(lista) {
    const lim = info?.adjuntos;
    if (!lista?.length || !puedeFotos() || !lim) return;
    for (const f of lista) {
      if (f.quitada || !f.blob || fotos.includes(f) || fotos.length >= lim.maxPorMensaje) continue;
      fotos.push(f);
      listaFotos.append(f.item.li);
    }
    fotos.forEach(pintarFoto);
    mostrarBandeja('');
  }

  /** Sin asistente (la cuenta quedó pendiente, el rol ya no lo usa): las fotos salen de la memoria. */
  function vaciarFotos() {
    for (const f of fotos.splice(0)) {
      f.quitada = true;
      f.control?.abort();
      f.item.li.remove();
      f.blob = null;
    }
    enviarAlSubir = null;
    bandejaAbierta = false;
    decirFotos('');
    pintarBandeja();
  }

  adjuntarBtn.addEventListener('click', () => {
    bandejaAbierta = bandeja.hidden;
    pintarBandeja();
    if (bandejaAbierta && !fotoCamaraBtn.disabled) fotoCamaraBtn.focus({ preventScroll: true });
  });
  fotoCamaraBtn.addEventListener('click', () => fotoCamaraIn.click());
  fotoGaleriaBtn.addEventListener('click', () => fotoGaleriaIn.click());
  for (const entradaFoto of [fotoCamaraIn, fotoGaleriaIn]) {
    entradaFoto.addEventListener('change', () => {
      const archivos = [...(entradaFoto.files || [])];
      entradaFoto.value = '';   // la misma foto se puede volver a elegir
      agregarFotos(archivos);
    });
  }

  // ── Eventos ──
  boton.addEventListener('click', () => abrir());
  cerrarBtn.addEventListener('click', () => cerrar({ foco: true }));
  ladoBtn.addEventListener('click', () => {
    alLado = !alLado;
    guardar();
    aplicarLado();
    alFinal(true);
  });
  anchoLado.addEventListener?.('change', aplicarLado);
  nuevaBtn.addEventListener('click', () => nuevaConversacion());
  verHistBtn.addEventListener('click', () => verHistorial(!historialAbierto));
  volverBtn.addEventListener('click', () => { verHistorial(false); entrada.focus({ preventScroll: true }); });
  detenerBtn.addEventListener('click', () => {
    locutor.callar();
    if (!turno) return;
    detenidoEn = Date.now();
    turno.control.abort();
  });
  hablarBtn.addEventListener('click', () => {
    // con la voz de la ventana apagada el botón se ve apagado: el toque la enciende (y deja encendido leer)
    const apagada = vozApagada();
    hablar = !hablar || apagada;
    guardar();
    if (hablar) {
      // el clic es el gesto que deja sonar la voz en esta ventana (y la enciende si la persona la había apagado)
      const v = vozHablada();
      if (apagada) v.encender(); else v.activar();
    } else locutor.callar();
    aplicarHablar();
  });

  function enviarDelCompositor() {
    const t = entrada.value;
    // Lo escrito se queda en el cuadro mientras no se puede enviar (un turno en curso, o se está trayendo una
    // conversación del historial): se manda con otro Enter
    if ((!t.trim() && !fotos.length) || turno || cargando || !info?.disponible) return;
    // Con fotos, todas tienen que estar subidas. Con una que falló no se envía (el mensaje saldría sin ella sin que se
    // note): hay que reintentarla o quitarla. Las que se preparan o suben se esperan: el mensaje sale solo al terminar
    if (fotos.some((f) => f.estado === 'error')) {
      mostrarBandeja('Una foto no subió: reinténtela o quítela antes de enviar.');
      return;
    }
    if (fotos.some(fotoEnCurso)) {
      enviarAlSubir = { voz: vozEntregando };
      mostrarBandeja('Se envía cuando terminen de subir las fotos…');
      return;
    }
    entrada.value = '';
    autoAltura();
    enviar(t, { fotos: fotos.slice() });
  }
  form.addEventListener('submit', (e) => { e.preventDefault(); enviarDelCompositor(); });
  entrada.addEventListener('keydown', (e) => {
    // Enter envía; Mayús+Enter es otra línea. Mientras se compone un carácter (teclados con acentos o IME), no
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      enviarDelCompositor();
    }
  });
  function autoAltura() {
    entrada.style.height = 'auto';
    entrada.style.height = `${Math.min(entrada.scrollHeight + 2, 160)}px`;
  }
  entrada.addEventListener('input', autoAltura);
  // Escribir corta la respuesta que se está leyendo (la persona ya está preguntando otra cosa)
  entrada.addEventListener('input', () => locutor.callar());

  panel.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || e.isComposing || document.querySelector('dialog[open]')) return;
    e.preventDefault();
    if (vozActiva()) { dictado.cancelar(); return; }   // primero, lo que se está oyendo o transcribiendo
    if (locutor.hablando()) { locutor.callar(); return; }   // después, la respuesta que se está leyendo
    if (historialAbierto) { verHistorial(false); verHistBtn.focus({ preventScroll: true }); } else cerrar({ foco: true });
  });

  // Un enlace del panel dentro de la conversación: en el celular se pliega para que se vea la vista que abre
  log.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-ruta]');
    if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey) plegar();
  });

  // Ajustes conectó o desconectó Mnemo, o guardó los ajustes del asistente: el estado se vuelve a pedir ya, sin recargar
  // la página (si el panel está abierto, pasa de la explicación a la conversación o al revés)
  window.addEventListener(EVENTO_ESTADO, () => { releerEstado(); });

  // Al terminar de pintar una vista (app.js): el foco vuelve al cuadro si la abrió el asistente; en el celular, una
  // vista nueva pliega el panel (la persona eligió otra cosa en el menú)
  window.addEventListener('vista', (e) => {
    const ruta = typeof e.detail?.ruta === 'string' ? e.detail.ruta : rutaActual();
    if (devolverFoco && abierto && !esMovil()) entrada.focus({ preventScroll: true });
    devolverFoco = false;
    if (ruta !== ultimaRuta) plegar();
    ultimaRuta = ruta;
    // En la presentación el panel flota (la vista ya le hace sitio); en las demás, vuelve al lado si estaba fijado. Y la
    // bienvenida dice qué tiene a la vista ahora
    aplicarLado();
    if (abierto) refrescarBienvenida();
  });

  // El teclado del celular achica la ventana visible: el panel sube con él para que el cuadro de texto se vea
  const vv = window.visualViewport;
  function ajustarTeclado() {
    if (!vv || !abierto || !esMovil()) { panel.style.removeProperty('--teclado'); return; }
    const teclado = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
    panel.style.setProperty('--teclado', `${teclado}px`);
  }
  vv?.addEventListener('resize', ajustarTeclado);
  vv?.addEventListener('scroll', ajustarTeclado);

  montado = { mostrar, ocultar };
  return montado;
}
