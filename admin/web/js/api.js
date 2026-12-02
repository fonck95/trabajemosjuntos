// Cliente de la API: cookie de sesión HttpOnly + cabecera CSRF en todo lo que cambia datos, tiempo límite,
// Idempotency-Key, reingreso sin perder lo escrito y catálogos en memoria con ETag (7.0).
import { url } from './base.js';
import { NOMBRES_ROL } from './modelo.js';

let csrf = null;
let alExpirar = () => {};
let alReingresar = null;   // abre el ingreso en un diálogo y resuelve con los datos de la sesión nueva
let alPendiente = () => {}; // 403 cambiar_clave o compromiso: la cuenta tiene algo pendiente

// uid 0 y permiso «*» son del administrador. El coordinador también tiene «*», menos lo de `excepto` (gestionar
// coordinadores, cambiar roles y los ajustes que son permisos). Sin `rol` (un servidor anterior a los usuarios) la
// sesión es la del administrador
export const sesion = { usuario: null, uid: null, rol: null, permisos: [], excepto: [], nombre: null,
  debeCambiarClave: false, compromisoPendiente: false };
export function configurar({ token, usuario, expira, uid, rol, permisos, excepto, nombre, debe_cambiar_clave,
  compromiso_pendiente, reingresar, pendiente }) {
  csrf = token;
  sesion.usuario = usuario;
  sesion.rol = rol || 'admin';
  sesion.uid = uid ?? (rol ? null : 0);
  sesion.permisos = Array.isArray(permisos) ? permisos : (rol ? [] : ['*']);
  sesion.excepto = Array.isArray(excepto) ? excepto : [];
  sesion.nombre = nombre ?? usuario ?? null;
  sesion.debeCambiarClave = !!debe_cambiar_clave;
  sesion.compromisoPendiente = !!compromiso_pendiente;
  if (expira) alExpirar = expira;
  if (reingresar) alReingresar = reingresar;
  if (pendiente) alPendiente = pendiente;
}

/** ¿La sesión tiene el permiso? La interfaz solo oculta: el servidor decide. */
export const puede = (permiso) => !sesion.excepto.includes(permiso)
  && (sesion.permisos.includes('*') || sesion.permisos.includes(permiso));

// Etiqueta visible de cada rol: la de modelo.js y, mientras su catálogo no lo traiga, «Coordinador»
const ROLES_VISIBLES = { admin: 'Administrador', coordinador: 'Coordinador', planillero: 'Planillero', consultor: 'Consultor' };
export const nombreRol = (rol) => NOMBRES_ROL[rol] || ROLES_VISIBLES[rol] || rol || '';

export const SIN_CONEXION = 'Sin conexión. Lo escrito sigue aquí; intente de nuevo';
// Tiempo límite: 15 s en lecturas y 30 s en escrituras. Lo que tarda por naturaleza (subir Excel, recalcular todas
// las ubicaciones, exportar) espera sin límite, como antes
const ESPERA_LECTURA = 15000;
const ESPERA_ESCRITURA = 30000;
const SIN_LIMITE = ['/api/importar', '/api/georreferenciar', '/api/exportar.xlsx'];

export class ErrorApi extends Error {
  constructor(estado, detalle) {
    const msg = typeof detalle === 'string' ? detalle : detalle?.mensaje || 'Error inesperado';
    super(msg);
    this.estado = estado;
    this.detalle = detalle;
    this.codigo = typeof detalle === 'object' && detalle ? detalle.codigo || null : null;
  }
}

/** Clave nueva para Idempotency-Key: el formulario la genera al abrirse y la reusa en cada reintento. */
export function nuevaClave() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  return [...b].map((x) => x.toString(16).padStart(2, '0')).join('');
}

// Formularios con cambios sin guardar: con uno abierto, un 401 abre el ingreso en un diálogo en vez de recargar
const pendientes = new Set();
/** Registra una función que dice si hay algo escrito sin guardar; devuelve la que la quita (al cerrar el formulario). */
export function registrarPendiente(fn) {
  pendientes.add(fn);
  return () => pendientes.delete(fn);
}
const probar = (fn) => { try { return !!fn(); } catch { return false; } };
const hayPendientes = () => [...pendientes].some(probar);
/** ¿Hay algo escrito sin guardar en otro formulario? `salvo` es la función de quien pregunta, que no cuenta: el
 * asistente se registra para no perder lo que se le escribe, pero recarga la vista solo si la vista no tiene cambios. */
export const hayCambiosSinGuardar = (salvo = null) => [...pendientes].some((fn) => fn !== salvo && probar(fn));

let reingreso = null; // un solo diálogo aunque fallen varias peticiones a la vez
function reingresar() {
  if (!alReingresar) return Promise.reject(new ErrorApi(401, 'La sesión terminó'));
  reingreso ||= Promise.resolve(alReingresar()).finally(() => { reingreso = null; });
  return reingreso;
}

// El CSRF de la sesión vigente: si otra pestaña ingresó de nuevo (la sesión venció, salió y volvió a entrar, cambió la
// clave), la cookie es de una sesión nueva y esta pestaña seguía con el CSRF de la vieja: todo guardado daba 403. Uno
// solo aunque fallen varias escrituras a la vez
let renovando = null;
function renovarCsrf() {
  renovando ||= (async () => {
    try {
      // Con tiempo límite, como toda lectura: con mala señal el guardado no queda colgado (vuelve el 403 de antes)
      const control = new AbortController();
      const reloj = setTimeout(() => control.abort(), ESPERA_LECTURA);
      const r = await fetch(url('/api/yo'), { credentials: 'same-origin', cache: 'no-store', signal: control.signal })
        .finally(() => clearTimeout(reloj));
      if (!r.ok) return false;
      const d = await r.json();
      // La cookie es de otra cuenta: lo de esta pestaña no se guarda con ella
      if ((d.uid ?? 0) !== (sesion.uid ?? 0) || !d.csrf) return false;
      configurar({ token: d.csrf, usuario: d.usuario, uid: d.uid, rol: d.rol, permisos: d.permisos, excepto: d.excepto,
        nombre: d.nombre, debe_cambiar_clave: d.debe_cambiar_clave, compromiso_pendiente: d.compromiso_pendiente });
      return true;
    } catch { return false; }
  })().finally(() => { renovando = null; });
  return renovando;
}

const NO_CAMBIO = Symbol('304');

// Opciones de cada petición: `clave` va como Idempotency-Key y `timeout` (ms) corta la espera con «Sin conexión» sin
// perder lo escrito (0: sin límite). `cabeceras` se suman a las de siempre; `alResponder(r)` recibe la respuesta.
// `keepalive` deja terminar la petición aunque la página pase al marcador (tel:) o a WhatsApp. `signal` (un
// AbortSignal de quien llama) corta la petición, también mientras llega la respuesta: lanza `ErrorApi(0)` con `codigo`
// `cancelada`, sin abrir el ingreso ni avisar de una cuenta pendiente por una respuesta que ya nadie espera
const CANCELADA = { codigo: 'cancelada', mensaje: 'Se canceló.' };
// La reunión en cuya pantalla (el modo reunión, /reuniones/N) se hace un cambio: va en la cabecera X-Reunion de las
// escrituras y el servidor la anota en la traza de la persona (app/trazas.py), aunque el cambio sea fuera de su horario
const RUTA_REUNION = /\/reuniones\/(\d+)\/?$/;
const reunionEnPantalla = () => RUTA_REUNION.exec(globalThis.location?.pathname || '')?.[1] || null;
async function pedir(metodo, ruta, cuerpo, op = {}, reintento = false) {
  const { formulario = false, clave = null, cabeceras = null, alResponder = null, keepalive = false } = op;
  const sinLimite = SIN_LIMITE.some((r) => ruta === r || ruta.startsWith(r + '?'));
  const timeout = op.timeout ?? (sinLimite ? 0 : metodo === 'GET' ? ESPERA_LECTURA : ESPERA_ESCRITURA);
  const o = { method: metodo, credentials: 'same-origin', headers: { ...(cabeceras || {}) } };
  if (metodo !== 'GET') {
    o.headers['X-CSRF-Token'] = csrf || '';
    const reunion = reunionEnPantalla();
    if (reunion) o.headers['X-Reunion'] = reunion;
  }
  if (clave) o.headers['Idempotency-Key'] = clave;
  if (keepalive) o.keepalive = true;
  if (cuerpo !== undefined) {
    if (formulario) o.body = cuerpo;
    else {
      o.headers['Content-Type'] = 'application/json';
      o.body = JSON.stringify(cuerpo);
    }
  }
  const externa = op.signal || null;
  const cancelada = () => !!externa?.aborted;
  let reloj = null, control = null;
  if (timeout > 0 || externa) {
    control = new AbortController();
    o.signal = control.signal;
  }
  if (timeout > 0) reloj = setTimeout(() => control.abort(), timeout);
  const cortar = () => control.abort();
  if (externa) {
    if (externa.aborted) control.abort();
    else externa.addEventListener('abort', cortar, { once: true });
  }
  let r, datos;
  try {
    try {
      r = await fetch(url(ruta), o);
    } catch (e) {
      // Sin señal o tiempo agotado: el formulario sigue abierto con lo escrito
      throw new ErrorApi(0, cancelada() ? CANCELADA : SIN_CONEXION);
    } finally {
      if (reloj) clearTimeout(reloj);
    }
    if (cancelada()) throw new ErrorApi(0, CANCELADA);
    // /api/yo sin sesión configurada es la pregunta del arranque («¿hay sesión?»), no una sesión que terminó
    if (r.status === 401 && ruta !== '/api/login' && !(ruta === '/api/yo' && !csrf)) {
      // Con algo escrito (o enviándolo), se ingresa de nuevo en un diálogo y se reintenta; si no, se recarga como antes
      if (!reintento && (metodo !== 'GET' || hayPendientes()) && alReingresar) {
        try { await reingresar(); } catch { throw new ErrorApi(401, 'La sesión terminó'); }
        if (cancelada()) throw new ErrorApi(0, CANCELADA);
        return pedir(metodo, ruta, cuerpo, op, true);
      }
      alExpirar();
      throw new ErrorApi(401, 'La sesión terminó');
    }
    alResponder?.(r);
    if (r.status === 304) return NO_CAMBIO;
    const tipo = r.headers.get('content-type') || '';
    try {
      datos = tipo.includes('json') ? await r.json() : await r.text();
    } catch {
      throw new ErrorApi(0, cancelada() ? CANCELADA : SIN_CONEXION);
    }
    if (cancelada()) throw new ErrorApi(0, CANCELADA);
  } finally {
    externa?.removeEventListener('abort', cortar);
  }
  if (!r.ok) {
    const e = new ErrorApi(r.status, datos?.detail ?? datos);
    // El servidor rechazó el CSRF antes de la ruta (sin efectos ni clave de idempotencia tomada): con el de la sesión
    // vigente se reintenta una vez
    if (r.status === 403 && e.codigo === 'csrf' && !reintento && metodo !== 'GET' && await renovarCsrf()) {
      if (cancelada()) throw new ErrorApi(0, CANCELADA);
      return pedir(metodo, ruta, cuerpo, op, true);
    }
    if (r.status === 403 && (e.codigo === 'cambiar_clave' || e.codigo === 'compromiso')) alPendiente(e.codigo);
    throw e;
  }
  return datos;
}

const conParams = (ruta, params) => (params
  ? ruta + '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== ''))
  : ruta);

// Catálogos de la sesión, revalidados con If-None-Match: el servidor responde 304 si no cambiaron
let catalogosGuardados = null;
let catalogosEnCurso = null;
async function catalogos({ forzar = false } = {}) {
  if (!catalogosEnCurso) {
    const previo = forzar ? null : catalogosGuardados;
    catalogosEnCurso = (async () => {
      let etiqueta = null;
      const op = { alResponder: (r) => { etiqueta = r.headers.get('etag'); } };
      if (previo) op.cabeceras = { 'If-None-Match': previo.etiqueta };
      let datos = await pedir('GET', '/api/catalogos', undefined, op);
      if (datos === NO_CAMBIO && previo) return previo.datos;
      if (datos === NO_CAMBIO) datos = await pedir('GET', '/api/catalogos', undefined, { alResponder: op.alResponder });
      catalogosGuardados = etiqueta ? { etiqueta, datos } : null;
      return datos;
    })().finally(() => { catalogosEnCurso = null; });
  }
  // Cada vista recibe su copia: lo que cambie no toca lo guardado
  return structuredClone(await catalogosEnCurso);
}
/** Olvida los catálogos guardados (al cerrar sesión). */
export function olvidarCatalogos() { catalogosGuardados = null; }

export const api = {
  get: (ruta, params, op) => {
    // Los catálogos sin parámetros salen de la memoria de la sesión (con revalidación)
    if (ruta === '/api/catalogos' && !params && !op) return catalogos();
    return pedir('GET', conParams(ruta, params), undefined, op);
  },
  post: (ruta, cuerpo, op) => pedir('POST', ruta, cuerpo ?? {}, op),
  patch: (ruta, cuerpo, op) => pedir('PATCH', ruta, cuerpo, op),
  put: (ruta, cuerpo, op) => pedir('PUT', ruta, cuerpo, op),
  del: (ruta, op) => pedir('DELETE', ruta, undefined, op),
  subir: (ruta, formData, op) => pedir('POST', ruta, formData, { timeout: 0, ...op, formulario: true }),
  catalogos,
};

// ───────── Respuestas en flujo (el asistente, docs/agente.md) ─────────
// Un POST cuya respuesta llega por partes: NDJSON, una línea JSON por evento. No pasa por `pedir` porque `pedir` junta
// la respuesta entera, pero sigue sus reglas: CSRF, reingreso en un diálogo ante un 401 (una vez), «Mi cuenta» ante una
// cuenta pendiente y el `detail` de la API en los errores de antes del flujo (409, 429, 503…).
const FLUJO_INACTIVIDAD = 60000;      // el servidor manda un latido cada ~15 s: un minuto callado es una conexión muerta
const FLUJO_LINEA_MAX = 2 * 1024 * 1024; // una línea sin fin de este tamaño no es del asistente
const FLUJO_CALLADO = 'El asistente dejó de responder. Intente de nuevo.';
export const FLUJO_CORTADO = 'Se cortó la conexión con el asistente antes de que terminara.';

/** POST a `ruta` con `cuerpo` y respuesta NDJSON: llama `alEvento(evento)` por cada línea, en orden (solo objetos con
 * `tipo`). Resuelve `true` cuando el servidor cierra el flujo y `false` si se cortó con `signal` («Detener»). Sin red,
 * sin datos durante `inactividad` ms o con la conexión caída a mitad lanza `ErrorApi(0)` con `codigo` `red`, `callado`
 * o `cortado`; un error de la API antes del flujo lanza `ErrorApi(estado, detail)`. */
export async function flujo(ruta, cuerpo, { alEvento, signal = null, inactividad = FLUJO_INACTIVIDAD } = {},
  reintento = false) {
  if (signal?.aborted) return false;
  const control = new AbortController();
  let callado = false; // lo cortó el reloj de inactividad, no la persona
  let reloj = null;
  const cortar = () => control.abort();
  const vigilar = () => {
    clearTimeout(reloj);
    reloj = setTimeout(() => { callado = true; control.abort(); }, inactividad);
  };
  const fallo = (codigo, mensaje) => new ErrorApi(0, { codigo, mensaje });
  signal?.addEventListener('abort', cortar, { once: true });
  vigilar();
  let terminado = false;
  try {
    let r;
    try {
      r = await fetch(url(ruta), {
        method: 'POST', credentials: 'same-origin', cache: 'no-store', signal: control.signal,
        body: JSON.stringify(cuerpo ?? {}),
        headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson', 'X-CSRF-Token': csrf || '' },
      });
    } catch {
      if (signal?.aborted && !callado) return false;
      throw callado ? fallo('callado', FLUJO_CALLADO) : fallo('red', SIN_CONEXION);
    }
    if (r.status === 401) {
      clearTimeout(reloj); // el diálogo de ingreso espera a la persona: no es inactividad
      if (!reintento && alReingresar) {
        try { await reingresar(); } catch { throw new ErrorApi(401, 'La sesión terminó'); }
        return flujo(ruta, cuerpo, { alEvento, signal, inactividad }, true);
      }
      alExpirar();
      throw new ErrorApi(401, 'La sesión terminó');
    }
    if (!r.ok) {
      let datos = null;
      try { datos = await r.json(); } catch { /* no era JSON */ }
      const e = new ErrorApi(r.status, datos?.detail ?? datos);
      if (r.status === 403 && (e.codigo === 'cambiar_clave' || e.codigo === 'compromiso')) alPendiente(e.codigo);
      throw e;
    }
    if (!r.body) throw fallo('cortado', FLUJO_CORTADO);
    const lector = r.body.getReader();
    const texto = new TextDecoder();
    let resto = '';
    const entregar = (linea) => {
      if (!linea.trim()) return;
      let ev;
      try { ev = JSON.parse(linea); } catch { console.warn('Asistente: una línea del flujo no es JSON'); return; }
      if (ev && typeof ev === 'object' && !Array.isArray(ev) && typeof ev.tipo === 'string') alEvento?.(ev);
    };
    for (;;) {
      let parte;
      try {
        parte = await lector.read();
      } catch {
        if (signal?.aborted && !callado) return false;
        throw callado ? fallo('callado', FLUJO_CALLADO) : fallo('cortado', FLUJO_CORTADO);
      }
      if (parte.done) break;
      vigilar();
      resto += texto.decode(parte.value, { stream: true });
      let i;
      while ((i = resto.indexOf('\n')) >= 0) {
        const linea = resto.slice(0, i);
        resto = resto.slice(i + 1);
        entregar(linea);
        if (signal?.aborted) return false; // «Detener» mientras se entregaban las líneas de un mismo trozo
      }
      if (resto.length > FLUJO_LINEA_MAX) throw fallo('cortado', FLUJO_CORTADO);
    }
    entregar(resto + texto.decode());
    terminado = true;
    return true;
  } finally {
    clearTimeout(reloj);
    signal?.removeEventListener('abort', cortar);
    // Al salir por un error o por «Detener», la conexión se cierra: el servidor deja de gastar en un turno sin lector
    if (!terminado) control.abort();
  }
}

/** Descarga un archivo de la API (exportaciones) respetando la sesión. Devuelve `{nombre, filas}`: el nombre del
 * archivo y, si la respuesta lo dice (`X-Filas` de /api/exportar.xlsx), cuántas filas lleva; si no lo dice, null. */
export async function descargar(ruta, params) {
  const r = await fetch(url(conParams(ruta, params)), { credentials: 'same-origin' });
  if (!r.ok) {
    let detalle = 'No se pudo descargar';
    try { detalle = (await r.json()).detail || detalle; } catch { /* no era JSON */ }
    throw new ErrorApi(r.status, detalle);
  }
  const nombre = /filename="([^"]+)"/.exec(r.headers.get('content-disposition') || '')?.[1] || 'descarga';
  const enlace = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement('a'), { href: enlace, download: nombre });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(enlace), 2000);
  const entero = (cabecera) => { const v = r.headers.get(cabecera); return /^\d+$/.test(v || '') ? Number(v) : null; };
  return { nombre, filas: entero('x-filas') };
}

// ───────── Borrador del formulario abierto (decisión 10.1.2) ─────────
// Solo el único formulario abierto, en sessionStorage (nunca en localStorage); se borra al guardar, al cancelar, al
// cerrar sesión o pasadas 2 h. Con BORRADOR_ACTIVO en false no queda nada en el dispositivo.
export const BORRADOR_ACTIVO = true;
const BORRADOR = 'yj_borrador';
const BORRADOR_MS = 2 * 3600 * 1000;

/** Guarda el borrador del formulario `clave` (reemplaza el de cualquier otro formulario). */
export function guardarBorrador(clave, datos) {
  if (!BORRADOR_ACTIVO) return;
  try { sessionStorage.setItem(BORRADOR, JSON.stringify({ clave, datos, t: Date.now(), uid: sesion.uid })); } catch { /* lleno o bloqueado */ }
}
/** El borrador del formulario `clave`, si es de esta sesión y tiene menos de 2 h; si no, null. */
export function leerBorrador(clave) {
  try {
    const b = JSON.parse(sessionStorage.getItem(BORRADOR) || 'null');
    if (!b || Date.now() - b.t > BORRADOR_MS || b.uid !== sesion.uid) { borrarBorrador(); return null; }
    return b.clave === clave ? b.datos : null;
  } catch { return null; }
}
/** Borra el borrador (de ese formulario, o cualquiera sin `clave`). */
export function borrarBorrador(clave) {
  try {
    const b = JSON.parse(sessionStorage.getItem(BORRADOR) || 'null');
    if (!clave || !b || b.clave === clave) sessionStorage.removeItem(BORRADOR);
  } catch { /* nada */ }
}
