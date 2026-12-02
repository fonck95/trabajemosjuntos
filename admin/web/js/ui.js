// Utilidades de interfaz: plantillas con escape, formato, avisos, diálogos e íconos.
import { CANALES_AUTORIZACION, ESTADOS_AUTORIZACION, autorizacionDe, textoAbordaje } from './modelo.js';

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ESC[c]);

class Crudo { constructor(s) { this.s = s; } toString() { return this.s; } }
/** Marca un texto como HTML de confianza (solo para fragmentos que arma el propio código). */
export const crudo = (s) => new Crudo(s);

/** Plantilla que escapa todo lo interpolado salvo fragmentos `crudo` o listas de ellos. */
export function html(partes, ...vals) {
  let s = partes[0];
  vals.forEach((v, i) => {
    if (Array.isArray(v)) s += v.map((x) => (x instanceof Crudo ? x.s : esc(x))).join('');
    else s += v instanceof Crudo ? v.s : esc(v);
    s += partes[i + 1];
  });
  return new Crudo(s);
}

export const $ = (sel, raiz = document) => raiz.querySelector(sel);
export const $$ = (sel, raiz = document) => [...raiz.querySelectorAll(sel)];

export function montar(el, contenido) {
  el.innerHTML = String(contenido);
  return el;
}

const NUM = new Intl.NumberFormat('es-CO');
export const num = (n) => (n == null ? '—' : NUM.format(n));
export const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
export function fecha(iso, conHora = false) {
  if (!iso) return '—';
  const d = new Date(iso.length <= 10 ? iso + 'T12:00:00' : iso);
  if (Number.isNaN(d.getTime())) return iso;
  let s = `${d.getDate()} ${MESES[d.getMonth()]} ${d.getFullYear()}`;
  if (conHora) s += ` · ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  return s;
}
/** ¿Es una fecha aaaa-mm-dd que existe? (1985-02-30 no: `Date` la correría al 2 de marzo) */
const fechaQueExiste = (v) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(v ?? ''));
  return !!m && +m[2] >= 1 && +m[2] <= 12 && +m[3] >= 1 && +m[3] <= new Date(Date.UTC(+m[1], +m[2], 0)).getUTCDate();
};
/** Un valor que puede ser una fecha aaaa-mm-dd (en tablas de «otros valores», cambios y conflictos): «7 mar 1985» si lo
 * es; cualquier otro valor, tal cual. */
export const fechaSiEs = (v) => (fechaQueExiste(v) ? fecha(v) : v);
/** La clave de un periodo como la agrupa el servidor: «2026-11-05» → «5 nov 2026», «2026-11» → «nov 2026» y la semana
 * ISO «2026-S46» → «9–15 nov 2026» (del lunes al domingo). Lo que no reconoce, tal cual. */
export function periodo(clave) {
  const s = String(clave ?? '');
  if (fechaQueExiste(s)) return fecha(s);
  let m = /^(\d{4})-(\d{2})$/.exec(s);
  if (m && +m[2] >= 1 && +m[2] <= 12) return `${MESES[+m[2] - 1]} ${m[1]}`;
  m = /^(\d{4})-S(\d{1,2})$/.exec(s);
  if (!m) return s;
  // El lunes de la semana 1 es el de la semana del 4 de enero
  const enero4 = Date.UTC(+m[1], 0, 4);
  const lunes = new Date(enero4 - ((new Date(enero4).getUTCDay() + 6) % 7) * 864e5 + (+m[2] - 1) * 7 * 864e5);
  const domingo = new Date(lunes.getTime() + 6 * 864e5);
  const [d1, m1, a1] = [lunes.getUTCDate(), MESES[lunes.getUTCMonth()], lunes.getUTCFullYear()];
  const [d2, m2, a2] = [domingo.getUTCDate(), MESES[domingo.getUTCMonth()], domingo.getUTCFullYear()];
  if (a1 !== a2) return `${d1} ${m1} ${a1} – ${d2} ${m2} ${a2}`;
  return m1 === m2 ? `${d1}–${d2} ${m2} ${a2}` : `${d1} ${m1} – ${d2} ${m2} ${a2}`;
}
export const mesCorto = (ym) => { const [a, m] = ym.split('-'); return `${MESES[+m - 1]} ${a.slice(2)}`; };
export const titulo = (s) => (s || '').toLowerCase().replace(/(^|\s)(\S)/g, (m, a, b) => a + b.toUpperCase())
  .replace(/\b(De|Del|La|Las|Los|Y|El|En)\b/g, (m, w, i) => (i ? m.toLowerCase() : m));
export const iniciales = (n) => (n || '?').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('');
export const hoy = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

/** Retrasa `fn` hasta que dejen de llamarla; `.cancel()` descarta la llamada pendiente (al salir de una vista). */
export function debounce(fn, ms = 250) {
  let t;
  const f = (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  f.cancel = () => clearTimeout(t);
  return f;
}

export function aviso(msg, tipo = 'ok', ms = 3600) {
  // Con un diálogo abierto el aviso va dentro de él: fuera quedaría debajo del fondo del modal
  const caja = [...document.querySelectorAll('dialog[open] > .avisos')].pop() || document.getElementById('avisos');
  const el = document.createElement('div');
  el.className = 'aviso' + (tipo === 'error' ? ' error' : '');
  el.textContent = msg;
  caja.append(el);
  setTimeout(() => el.remove(), ms);
}

/** Muestra el error de una acción (el 401 ya lo avisa api.js al cerrar la sesión). */
export function avisoError(err, ms = 6000) {
  if (err?.estado === 401) return;
  aviso(err?.message || 'Error inesperado', 'error', ms);
}

/** El texto del aviso tras exportar a Excel (`r`: lo que devuelve `descargar` de api.js): cuántas personas lleva el
 * archivo, que es el total de la lista con los mismos filtros. Si la respuesta no trae la cifra, el aviso de siempre. */
export function textoExportacion(r) {
  if (r?.filas == null) return 'Exportación lista (quedó registrada en la auditoría)';
  return `Excel con ${num(r.filas)} ${r.filas === 1 ? 'persona' : 'personas'} (quedó registrada en la auditoría).`;
}

/** Los parámetros de las exportaciones del panel (Habitantes, la base única y el mapa): traen a todas las personas de
 * lo filtrado, también a quien marcó «No autorizó» (la autorización no cuenta para exportar ni para contar). */
export const EXPORTAR_TODAS = Object.freeze({ incluir_sin_autorizacion: 1 });

/**
 * Diálogo modal. `cuerpo` es HTML (crudo); devuelve {el, cerrar, listo} donde `listo` resuelve al cerrar.
 *
 * `sucio(el)` dice si hay algo escrito que se perdería: con eso, tocar el fondo o Escape (gestos que se hacen sin
 * querer, sobre todo en el celular, donde la hoja deja a la vista una franja del fondo) preguntan antes de descartar.
 * Cerrar con un botón (✕, «Cancelar») es a propósito y no pregunta. Para formularios simples sirve `hayEscrito`.
 *
 * `ocupado(el)` dice si se está guardando: mientras tanto el fondo y Escape no preguntan ni cierran, porque lo escrito
 * ya va en camino al servidor (preguntar «¿Descartar?» sería falso, y descartar dejaría la vista sin lo que sí se
 * guardó). Al terminar, el formulario se cierra con `cerrar`, que también quita la pregunta si quedó alguna abierta.
 *
 * El evento 'close' llega a los demás oyentes solo cuando el diálogo terminó: si lo cerró el navegador y se vuelve a
 * abrir, no se propaga (un formulario que se desregistra al cerrarse seguiría a la vista sin contar como pendiente).
 */
export function dialogo({ titulo: t, cuerpo, pie = '', ancho = false, alAbrir, sucio = null, ocupado = null }) {
  const d = document.createElement('dialog');
  if (ancho) d.classList.add('ancho');
  // Sin pie, lo último del diálogo es el cuerpo: en el celular deja el margen de la barra de inicio del iPhone
  if (!pie) d.classList.add('sin-pie');
  d.innerHTML = String(html`<div class="cab"><h2>${t}</h2><button type="button" class="btn fantasma cerrar-dialogo" data-cerrar aria-label="Cerrar">${icono('cerrar')}</button></div>
    <div class="cuerpo">${cuerpo}</div>${pie ? html`<div class="pie">${pie}</div>` : ''}<div class="avisos" role="status" aria-live="polite"></div>`);
  document.body.append(d);
  let resolver;
  const listo = new Promise((r) => (resolver = r));
  let cerrado = false, pregunta = null;
  const cerrar = (v) => { cerrado = true; pregunta?.cerrar(null); d.close(); d.remove(); resolver(v); };
  const segun = (fn) => { try { return typeof fn === 'function' && !!fn(d); } catch { return false; } };
  const hayAlgo = () => segun(sucio), guardando = () => segun(ocupado);
  // Fondo o Escape: si hay algo escrito, se confirma antes de perderlo (una sola pregunta a la vez); guardando, nada
  async function descartar() {
    if (cerrado || pregunta || guardando()) return;
    if (hayAlgo()) {
      pregunta = abrirConfirmacion('¿Descartar lo escrito? Se pierde lo que anotó en este formulario.', { si: 'Descartar', no: 'Seguir escribiendo', peligro: true });
      const si = (await pregunta.listo) === true;
      pregunta = null;
      if (!si || cerrado) return;
    }
    cerrar(null);
  }
  d.addEventListener('click', (e) => {
    if (e.target.closest('[data-cerrar]')) cerrar(null);
    else if (e.target === d) descartar();
  });
  d.addEventListener('cancel', (e) => {
    // Chromium deja de permitir que se cancele un Escape repetido sin otro gesto de por medio (`cancelable` falso):
    // ahí el diálogo se cierra igual y lo atiende 'close', más abajo
    if (!e.cancelable) return;
    e.preventDefault();
    descartar();
  });
  d.addEventListener('close', (e) => {
    if (cerrado) return;
    // Lo cerró el navegador (no `cerrar`): guardando o con algo escrito se vuelve a abrir tal cual (y con algo escrito
    // se pregunta); si no, se termina. Este oyente es el primero: reabierto, el 'close' no sigue a los demás
    if (guardando() || hayAlgo()) { e.stopImmediatePropagation(); d.showModal(); descartar(); } else cerrar(null);
  });
  d.showModal();
  alAbrir?.(d, cerrar);
  return { el: d, cerrar, listo };
}

/** La confirmación como diálogo ({el, cerrar, listo}): `dialogo` la necesita para quitarla si el formulario se cierra. */
function abrirConfirmacion(texto, { si = 'Confirmar', no = 'Cancelar', peligro = false } = {}) {
  const c = dialogo({
    titulo: 'Confirmar',
    cuerpo: html`<p>${texto}</p>`,
    pie: html`<button class="btn" data-cerrar>${no}</button><button class="btn ${peligro ? 'primario' : 'oscuro'}" data-si>${si}</button>`,
  });
  c.el.querySelector('[data-si]').addEventListener('click', () => c.cerrar(true));
  return c;
}

export function confirmar(texto, op) {
  return abrirConfirmacion(texto, op).listo.then((v) => v === true);
}

/**
 * ¿Algún campo de `raiz` tiene un valor distinto del que traía al pintarse? (texto escrito, casilla marcada, otra
 * opción elegida). Es el `sucio` de los diálogos con un formulario simple, que no llevan la cuenta de lo tocado.
 */
export function hayEscrito(raiz) {
  return $$('input, select, textarea', raiz).some((x) => {
    if (x.disabled || x.type === 'hidden') return false;
    if (x.type === 'file') return x.files?.length > 0;
    if (x.type === 'checkbox' || x.type === 'radio') return x.checked !== x.defaultChecked;
    if (x.tagName === 'SELECT') {
      const ops = [...x.options];
      if (x.multiple) return ops.some((o) => o.selected !== o.defaultSelected);
      // Sin `selected` en el HTML, la elegida al pintar es la primera
      const inicial = ops.reduce((k, o, i) => (o.defaultSelected ? i : k), ops.length ? 0 : -1);
      return x.selectedIndex !== inicial;
    }
    return x.value !== x.defaultValue;
  });
}

/**
 * ¿Hay en `raiz` una fecha u hora escrita que no es válida (31/02, «07/03/198»)? js/campos.js deja vacío el campo de
 * siempre mientras tanto: guardar así la perdería en silencio. Muestra el error, enfoca el primero y devuelve true
 * para que la vista no guarde. Los formularios que se envían con submit ya lo hacen solos (campos.js).
 */
export function fechaMalEscrita(raiz) {
  // Una fecha escondida (el «¿Cuándo?» de «Volver a llamar» tras elegir otro resultado) no frena el guardado: no se ve
  // ni se envía
  const malo = [...raiz.querySelectorAll('.campo-escrito > input:first-child')]
    .find((x) => !x.disabled && !x.closest('[hidden]') && x.value.trim() && x.validity.customError);
  if (!malo) return false;
  malo.dispatchEvent(new Event('blur'));
  // Al salir se leyó bien («07/03/85» → 1985-03-07): esta no frena; se miran las demás
  if (!malo.validity.customError) return fechaMalEscrita(raiz);
  malo.closest('details')?.setAttribute('open', '');
  malo.focus();
  return true;
}

export function datosForm(form) {
  const d = {};
  for (const el of form.elements) {
    if (!el.name || el.disabled) continue;
    if (el.type === 'checkbox') d[el.name] = el.checked;
    else if (el.type === 'number') d[el.name] = el.value === '' ? null : Number(el.value);
    else d[el.name] = el.value.trim() === '' ? null : el.value.trim();
  }
  return d;
}

const P = {
  panel: '<path d="M3 13h8V3H3zm10 8h8V11h-8zM3 21h8v-6H3zm10-18v6h8V3z"/>',
  mapa: '<path d="m9 4-6 2v14l6-2 6 2 6-2V4l-6 2-6-2zm0 0v14m6-12v14" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  personas: '<path d="M16 11a4 4 0 1 0-4-4 4 4 0 0 0 4 4zm-8 0a3 3 0 1 0-3-3 3 3 0 0 0 3 3zm0 2c-2.7 0-6 1.3-6 3.5V19h7v-2.5c0-1 .4-2 1.2-2.8A9 9 0 0 0 8 13zm8 0c-3 0-7 1.5-7 4v2h14v-2c0-2.5-4-4-7-4z"/>',
  reuniones: '<path d="M7 2v2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2V2h-2v2H9V2zm-2 8h14v10H5zm2 2v2h2v-2zm4 0v2h2v-2zm4 0v2h2v-2z"/>',
  calidad: '<path d="m12 2 8 3v6c0 5-3.4 9.4-8 11-4.6-1.6-8-6-8-11V5zm-1.2 13.4 6-6-1.4-1.4-4.6 4.6-2.2-2.2L7.2 11.8z"/>',
  importar: '<path d="M12 3v11m0 0-4-4m4 4 4-4M4 17v3h16v-3" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  ajustes: '<path d="M19.4 13a7.5 7.5 0 0 0 0-2l2.1-1.6-2-3.5-2.5 1a7.6 7.6 0 0 0-1.7-1L15 3h-4l-.4 2.9a7.6 7.6 0 0 0-1.7 1l-2.5-1-2 3.5L6.6 11a7.5 7.5 0 0 0 0 2l-2.1 1.6 2 3.5 2.5-1a7.6 7.6 0 0 0 1.7 1L11 21h4l.4-2.9a7.6 7.6 0 0 0 1.7-1l2.5 1 2-3.5zM13 15.5A3.5 3.5 0 1 1 16.5 12 3.5 3.5 0 0 1 13 15.5z"/>',
  buscar: '<path d="m21 21-4.3-4.3M10.5 18a7.5 7.5 0 1 1 0-15 7.5 7.5 0 0 1 0 15z" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  mas: '<path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
  salir: '<path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  luna: '<path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  descargar: '<path d="M12 4v11m0 0-4-4m4 4 4-4M4 19h16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  pin: '<path d="M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 14.5 9 2.5 2.5 0 0 1 12 11.5z"/>',
  trabajo: '<path d="M4 7h16v12H4zm5 0V4h6v3M4 12h16" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  usuarios: '<path d="M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-7 10a7 7 0 0 1 14 0M16 3.5a4 4 0 0 1 0 7.5M18 14a6 6 0 0 1 4 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  cuenta: '<path d="M12 12a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zm-8 9a8 8 0 0 1 16 0" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  zona: '<path d="m5 7 8-4 8 7-4 10-12-3z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="5" cy="7" r="2"/><circle cx="13" cy="3" r="2"/><circle cx="21" cy="10" r="2"/><circle cx="17" cy="20" r="2"/><circle cx="5" cy="17" r="2"/>',
  telefono: '<path d="M6.6 10.8a15.1 15.1 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.6 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1 11.4 11.4 0 0 0 .6 3.6 1 1 0 0 1-.25 1z"/>',
  acercamiento: '<path d="M4 4h16v12H9l-5 4zm4 5h8m-8 3h5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  whatsapp: '<path d="M12 3a9 9 0 0 0-7.8 13.5L3 21l4.6-1.2A9 9 0 1 0 12 3zm4.4 12.4c-.2.5-1.1 1-1.6 1-.4.1-1 .1-1.6-.1a10 10 0 0 1-1.4-.5 11 11 0 0 1-4.3-3.8c-.5-.7-.9-1.5-.9-2.4 0-.9.5-1.4.7-1.6.2-.2.4-.3.6-.3h.4c.1 0 .3 0 .5.4l.7 1.6c.1.1.1.3 0 .4l-.3.5-.3.3c-.1.1-.2.3-.1.5.1.2.6 1 1.3 1.6.9.8 1.6 1 1.9 1.2.2.1.4.1.5-.1l.7-.8c.2-.2.3-.2.5-.1l1.5.7c.2.1.4.2.4.3.1.1.1.6-.2 1.2z"/>',
  gps: '<circle cx="12" cy="12" r="3.5"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M12 5.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  puntos: '<circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/>',
  siguiente: '<path d="M5 12h13m-5-6 6 6-6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
  hogar: '<path d="m3 11 9-7 9 7M5 9.5V20h5v-6h4v6h5V9.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  completar: '<path d="M4 20h4L19 9l-4-4L4 16zm9-13 4 4" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  filtro: '<path d="M3 5h18l-7 8v6l-4 2v-8z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  // La presentación de la propuesta (web/js/vistas/presentacion.js)
  presentacion: '<path d="M3 4h18M5 4v11h14V4M12 15v3m-4 3 4-3 4 3M9 11l2-2 2 2 3-3" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  anterior: '<path d="M19 12H6m5-6-6 6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
  pantalla: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  proyector: '<path d="M4 5h16v11H4zM8 20h8M12 16v4M14 3h6v6M20 3l-7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  presentador: '<path d="M12 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM5 21v-1.5A5.5 5.5 0 0 1 10.5 14h3a5.5 5.5 0 0 1 5.5 5.5V21M9 4.5l1-2.5 1 1.6L12 1.8l1 1.8 1-1.6 1 2.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  // Asistente del panel (web/js/agente.js)
  agente: '<path d="M10 2.5 12 8l5.5 2L12 12l-2 5.5L8 12l-5.5-2L8 8zM18 13l1.1 2.9L22 17l-2.9 1.1L18 21l-1.1-2.9L14 17l2.9-1.1z"/>',
  enviar: '<path d="M12 19V5m0 0-6 6m6-6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
  detener: '<rect x="6.5" y="6.5" width="11" height="11" rx="2"/>',
  // preguntar por voz (web/js/dictado.js)
  microfono: '<path d="M12 3.5a3 3 0 0 0-3 3V11a3 3 0 0 0 6 0V6.5a3 3 0 0 0-3-3zM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21m-3.5 0h7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  // el recorrido narrado de la presentación (la tarjeta del chat y la barra de la vista)
  voz: '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  pausa: '<rect x="6.5" y="5" width="3.6" height="14" rx="1"/><rect x="13.9" y="5" width="3.6" height="14" rx="1"/>',
  reproducir: '<path d="M8 5.2v13.6a.8.8 0 0 0 1.2.7l10.5-6.8a.8.8 0 0 0 0-1.4L9.2 4.5A.8.8 0 0 0 8 5.2z"/>',
  repetir: '<path d="M4.5 12a7.5 7.5 0 1 0 2.4-5.5M4.5 4v4.5H9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  historial: '<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1M3.5 4v4.5H8M12 7.5V12l3 2" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  lado: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M14.5 5v14" fill="none" stroke="currentColor" stroke-width="2"/>',
  nueva: '<path d="M11 4H5.5A1.5 1.5 0 0 0 4 5.5v13A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V13M17.5 3.5l3 3L12 15H9v-3z" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  cerrar: '<path d="M6 6l12 12M18 6 6 18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
  basura: '<path d="M4 7h16M10 11v6m4-6v6M9 7V4.5h6V7m-9 0 1 13h10l1-13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  hecho: '<path d="m5 12.5 4.5 4.5L19 7" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>',
  alerta: '<path d="M12 3.5 2.5 20h19zM12 10v4.5m0 2.7v.1" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  reloj: '<path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-13.5V12l3 2" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  abajo: '<path d="M12 5v14m0 0-6-6m6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
  info: '<path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-10v5.5m0-8.6v.1" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  // las fotos de planillas físicas (el cuadro de escribir del asistente y Importar y exportar → Planillas por foto):
  // tomar con la cámara, elegir de la galería y girar 90° a la derecha
  camara: '<path d="M4 8h3l1.6-2.5h6.8L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="13" r="3.5" fill="none" stroke="currentColor" stroke-width="2"/>',
  galeria: '<rect x="3.5" y="4.5" width="17" height="15" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="m4 17 5-5 4 4 2.5-2.5L20 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="15.5" cy="9" r="1.6"/>',
  girar: '<path d="M19.5 12a7.5 7.5 0 1 1-2.4-5.5M19.5 4v4.5H15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  // lo que hace cada paso del plan guiado con la maqueta (los chips de la tarjeta del chat: `HACE` de agente-recorrido.js)
  capas: '<path d="m12 3.5 9 4.5-9 4.5L3 8zM3 12.5 12 17l9-4.5M3 16.5 12 21l9-4.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  aislar: '<rect x="8.5" y="8.5" width="7" height="7" rx="1.5"/><path d="M4 8.5V4h4.5M15.5 4H20v4.5M20 15.5V20h-4.5M8.5 20H4v-4.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  partes: '<path d="M5 13h14v7H5zM4 8.5l8-4.5 8 4.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  recorrer: '<circle cx="5" cy="18" r="2.2"/><path d="M8 17c3.5-.6 3.6-3.6 5.5-6.4 1.4-2 3.3-3.3 6-3.6M16.5 3.8 20 7l-3.5 3.2" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  mirar: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="12" r="3"/>',
  animar: '<path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 8.3v7.4a.5.5 0 0 0 .8.4l5-3.7a.5.5 0 0 0 0-.8l-5-3.7a.5.5 0 0 0-.8.4z"/>',
};
// Los íconos salen de la tabla P (texto fijo de este archivo): por eso se marcan como HTML sin pasar por `crudo`
export const icono = (n) => new Crudo(`<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">${P[n] || ''}</svg>`);

/** ¿Pantalla de celular? (la misma frontera de 900 px de app.css) */
export const esMovil = () => matchMedia('(max-width: 900px)').matches;
const NOMBRES_PRECISION = {
  direccion: 'Dirección exacta', manual: 'Puesta a mano', direccion_aprox: 'Dirección aproximada', barrio: 'Barrio', sector: 'Sector',
  caserio: 'Caserío', centro_poblado: 'Centro poblado', vereda: 'Vereda', corregimiento: 'Corregimiento', sin: 'Sin ubicar',
};
export const precisionNombre = (p) => NOMBRES_PRECISION[p || 'sin'] || p;
export const chipPrecision = (p) => {
  const clase = p === 'direccion' || p === 'manual' ? 'verde' : p ? 'azul' : 'ambar';
  return html`<span class="chip ${clase}">${precisionNombre(p)}</span>`;
};
export const FUENTES = {
  tramites: 'Trámites', cedulas: 'Base con cédula', general: 'Base general', reunion: 'Reunión', manual: 'Registro manual',
  planilla: 'Planilla de campo', consultor: 'Consultor', otra_base: 'Otra base', panel: 'Panel',
};

// ───────── Código de color por fuente (css/fuentes.css) ─────────
/** Fuentes visibles de un dato, en orden de confianza (la más segura primero, como `modelo.CONFIANZA`): nombre, letra
 * de la insignia, grupo y una línea para la leyenda. El grupo da la forma, que no depende del color (daltonismo):
 * «equipo» (lo capturó una persona: insignia rellena), «base» (una base importada: solo borde) u «otra» (la ficha
 * unida o una fuente sin catalogar: borde punteado). La letra va siempre: el color nunca es la única señal. */
export const FUENTES_INFO = {
  titular: { nombre: 'Titular en la Registraduría', letra: '✓', grupo: 'equipo', ayuda: 'votación verificada con el titular en la Registraduría.' },
  equipo: { nombre: 'Equipo (panel)', letra: 'E', grupo: 'equipo', ayuda: 'lo escribió una persona del equipo en el panel.' },
  reunion: { nombre: 'Reunión', letra: 'R', grupo: 'equipo', ayuda: 'ficha dada de alta en una reunión.' },
  consultor: { nombre: 'Consultor', letra: 'C', grupo: 'equipo', ayuda: 'lo dictó el titular a un consultor.' },
  planilla: { nombre: 'Planilla de campo', letra: 'P', grupo: 'equipo', ayuda: 'planilla que llenó el equipo en campo.' },
  cedulas: { nombre: 'Base con cédula', letra: 'B', grupo: 'base', ayuda: 'base unificada con cédula, importada.' },
  general: { nombre: 'Base general', letra: 'G', grupo: 'base', ayuda: 'base general de la campaña (concejales, líderes, votantes y grupos), importada.' },
  otra_base: { nombre: 'Otra base', letra: 'O', grupo: 'base', ayuda: 'una base importada.' },
  tramites: { nombre: 'Trámites', letra: 'T', grupo: 'base', ayuda: 'base de trámites por vereda, sin cédula.' },
  fusion: { nombre: 'Ficha unida', letra: 'U', grupo: 'otra', ayuda: 'vino de una ficha que se unió a esta.' },
  otra: { nombre: 'Otra fuente', letra: '?', grupo: 'otra', ayuda: 'una fuente que el panel no conoce.' },
};
const ORDEN_FUENTES = Object.keys(FUENTES_INFO);

/** Clave visible de una fuente tal como se guarda: `manual` y `panel` son lo mismo (lo escribió el equipo, sin
 * distinguir rol), `fusion:<id>` es «ficha unida» (la fusión no guarda la fuente original del valor) y lo que el panel
 * no conoce (`cruce`, que es un método, o una clave nueva) es `otra`. Sin fuente, null: no se pinta nada. */
export function claveFuente(f) {
  if (f == null || f === '') return null;
  const s = String(f);
  if (s === 'manual' || s === 'panel') return 'equipo';
  if (s === 'fusion' || s.startsWith('fusion:')) return 'fusion';
  return Object.hasOwn(FUENTES_INFO, s) ? s : 'otra';
}
export const nombreFuente = (f) => FUENTES_INFO[claveFuente(f)]?.nombre ?? '';

/** Insignia de una fuente: círculo con su letra y su color, con el nombre completo en `title` y `aria-label`; con
 * `conNombre`, chip con la letra y el nombre a la vista. '' si no hay fuente. */
export function insigniaFuente(f, { conNombre = false } = {}) {
  const k = claveFuente(f);
  if (!k) return '';
  const { nombre, letra, grupo } = FUENTES_INFO[k];
  if (conNombre) {
    return html`<span class="fuente con-nombre" data-fuente="${k}" data-grupo="${grupo}" title="Fuente: ${nombre}"><span class="letra" aria-hidden="true">${letra}</span><span class="sr">Fuente: </span>${nombre}</span>`;
  }
  return html`<span class="fuente" data-fuente="${k}" data-grupo="${grupo}" role="img" title="Fuente: ${nombre}" aria-label="Fuente: ${nombre}">${letra}</span>`;
}

/** Las insignias de una lista de fuentes, sin repetidos (`manual` y `panel` dan una sola) y en orden de confianza. */
export function insigniasFuentes(lista, { conNombre = false } = {}) {
  const claves = [...new Set((Array.isArray(lista) ? lista : []).map(claveFuente).filter(Boolean))]
    .sort((a, b) => ORDEN_FUENTES.indexOf(a) - ORDEN_FUENTES.indexOf(b));
  return claves.length ? html`<span class="fuentes">${claves.map((k) => insigniaFuente(k, { conNombre }))}</span>` : '';
}

/** Las fuentes que cada rol puede ver: A y K ven «cedulas» y «general» tal cual; P las recibe como «otra_base»
 * (`proyeccion.neutralizar_fuente`), porque esas bases traen listas de origen, partido y liderazgo. */
const BASES_POLITICAS = ['cedulas', 'general'];
export const fuentesVisibles = (administra) => ORDEN_FUENTES.filter((k) => (administra ? k !== 'otra_base' : !BASES_POLITICAS.includes(k)));

/** Leyenda plegable de los colores, solo con las fuentes de `claves` (las que el rol puede ver: `fuentesVisibles`). */
export function leyendaFuentes(claves) {
  const ks = [...new Set((claves || []).map(claveFuente).filter(Boolean))]
    .sort((a, b) => ORDEN_FUENTES.indexOf(a) - ORDEN_FUENTES.indexOf(b));
  if (!ks.length) return '';
  return html`<details class="leyenda-fuentes"><summary>¿Qué significan los colores?</summary>
    <ul>${ks.map((k) => html`<li data-fuente="${k}">${insigniaFuente(k)}<span><b>${FUENTES_INFO[k].nombre}</b>: ${FUENTES_INFO[k].ayuda}</span></li>`)}</ul>
    <p class="nota-fuentes">Rellena: la capturó el equipo. Solo con borde: una base importada. Borde punteado: ficha unida u otra fuente. La letra dice siempre cuál es.</p></details>`;
}

/** Chip de abordaje de una fila o ficha (4.6). */
export const chipAbordaje = (ab) => {
  const { clase, texto } = textoAbordaje(ab);
  return html`<span class="chip ${clase}">${texto}</span>`;
};

/** Chip de autorización, con los canales si autorizó. */
export const chipAutorizacion = (p, { conCanales = true } = {}) => {
  const a = autorizacionDe(p);
  const clase = a.estado === 'si' ? 'verde' : a.estado === 'no' || a.estado === 'revocada' ? 'rojo' : 'ambar';
  const canales = conCanales && a.estado === 'si' && a.canales?.length
    ? ' · ' + a.canales.map((c) => CANALES_AUTORIZACION[c] || c).join(', ') : '';
  const sinHabilitar = a.estado === 'si' && a.habilitado === false ? ' (por confirmar)' : '';
  return html`<span class="chip ${clase}" title="Autorización de tratamiento de datos">${ESTADOS_AUTORIZACION[a.estado] || a.estado}${canales}${sinHabilitar}</span>`;
};
