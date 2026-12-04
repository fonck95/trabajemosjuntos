// Registradas y modificadas (A y K): lo que el equipo le hizo a las fichas, a la vista desde Habitantes y desde el
// Panel, sin ir a Usuarios. La barra de Habitantes elige el periodo (hoy, ayer, 7 o 30 días, o dos fechas), qué fichas
// (las registradas, las modificadas o las dos) y quién lo hizo; cada cifra es el total que la lista muestra con ese
// filtro (`GET /api/personas/actividad`, que cuenta con la misma consulta de `GET /api/personas`). La cifra de cada
// periodo y la de «Intervenidas» (la de defecto) son el total: las personas registradas o modificadas, cada una una
// vez (`las_dos`), que es lo que trae el Excel. «Registradas» + «Modificadas» = «Intervenidas»: las modificadas no
// incluyen a las registradas en el mismo periodo, así que nadie cuenta dos veces. La tarjeta del Panel trae
// lo mismo con la serie de los últimos 14 días. Los filtros que viajan en la dirección son `cambio_tipo`, `cambio_desde`, `cambio_hasta` y
// `cambio_por` (app/api/filtros.py).
import { api, nombreRol } from '../api.js';
// El globo de los gráficos (data-gt / data-gd) lo pone graficos.js al cargarse
import '../graficos.js';
import { ETIQUETAS_CAMPOS, hoyColombia } from '../modelo.js';
import { $, aviso, fecha, html, montar, num } from '../ui.js';

const ZONA_MS = 5 * 3600 * 1000; // Colombia: UTC−5, sin horario de verano

export const CLAVES_CAMBIO = ['cambio_tipo', 'cambio_desde', 'cambio_hasta', 'cambio_por'];
// El color acompaña a la serie (registradas, modificadas) en la barra, la tabla y la gráfica: el texto va en tinta
export const COLOR = { registradas: 'var(--s1)', modificadas: 'var(--s2)' };
const PERIODOS = [['hoy', 'Hoy'], ['ayer', 'Ayer'], ['7d', '7 días'], ['30d', '30 días']];
const NOMBRE_PERIODO = { hoy: 'hoy', ayer: 'ayer', '7d': 'en los últimos 7 días', '30d': 'en los últimos 30 días' };
const DIAS = { hoy: [0, 0], ayer: [1, 1], '7d': [6, 0], '30d': [29, 0] };
// [valor de `cambio_tipo`, rótulo del botón, la cifra del resumen que lleva]. «Intervenidas» va primero y es la de
// defecto: toda ficha registrada o modificada en el periodo, una vez cada una (lo que trae el Excel)
const TIPOS = [['', 'Intervenidas', 'las_dos'], ['creado', 'Registradas', 'registradas'], ['actualizado', 'Modificadas', 'modificadas']];

const mover = (iso, dias) => new Date(Date.parse(`${iso}T12:00:00Z`) + dias * 864e5).toISOString().slice(0, 10);
const esDia = (v) => /^\d{4}-\d{2}-\d{2}$/.test(v || '');

/** Los días (incluidos) de un periodo rápido, contados desde `hoy` (el día de Colombia). */
export function rangoDe(clave, hoy = hoyColombia()) {
  const [a, b] = DIAS[clave] || [0, 0];
  return { desde: mover(hoy, -a), hasta: mover(hoy, -b) };
}

/** Qué periodo son esas dos fechas: una clave rápida, «fechas» (otro rango) o «» (ninguno). */
export function periodoDe(desde, hasta, hoy = hoyColombia()) {
  if (!desde && !hasta) return '';
  for (const [k] of PERIODOS) { const r = rangoDe(k, hoy); if (r.desde === desde && r.hasta === hasta) return k; }
  return 'fechas';
}

/** La dirección de Habitantes con ese filtro de cambio (para los enlaces del Panel y de Usuarios). */
export function enlaceActividad({ tipo = '', desde = '', hasta = '', por = null } = {}) {
  const p = new URLSearchParams();
  if (tipo) p.set('cambio_tipo', tipo);
  if (desde) p.set('cambio_desde', desde);
  if (hasta) p.set('cambio_hasta', hasta);
  if (por != null && por !== '') p.set('cambio_por', String(por));
  p.set('orden', tipo === 'creado' ? 'creado' : 'reciente');
  return `/personas?${p}`;
}

export const pedirActividad = (desde, hasta) => api.get('/api/personas/actividad', {
  ...(desde ? { desde } : {}), ...(hasta ? { hasta } : {}) });

// Lo que dice la auditoría de un cambio, en una frase corta
const ACCIONES_CAMBIO = {
  editar: 'Editó', nota: 'Agregó una nota', borrar_nota: 'Borró una nota', asistencia: 'Registró su asistencia',
  quitar_asistencia: 'Quitó su asistencia', fusionar: 'Unió fichas duplicadas', ubicar: 'La ubicó en el mapa',
  ubicacion_automatica: 'Ubicación recalculada', cruce_automatico: 'Cruce automático por nombre',
  telefono_agregar: 'Agregó un teléfono', telefono_estado: 'Marcó un teléfono', telefono_principal: 'Cambió el teléfono principal',
  telefono_retirar: 'Retiró un teléfono', telefono_corregir: 'Corrigió un teléfono',
  quitar_cedula_anterior: 'Quitó una cédula anterior', autorizacion: 'Registró la autorización', acercamiento: 'Registró un acercamiento',
  anular_acercamiento: 'Anuló un acercamiento', actualizacion_atendida: 'Actualizó los datos pendientes',
  pedir_actualizacion: 'Pidió actualizar sus datos', situacion: 'Reportó su situación',
  no_disponible: 'Marcó un dato que no tiene', reportar_duplicado: 'Reportó un duplicado',
  rechazar_coincidencia: 'Descartó una coincidencia', solicitud_crear: 'Registró una solicitud',
  solicitud_editar: 'Respondió una solicitud', resolver_conflicto: 'Resolvió un conflicto de cédula',
  asignar_lider: 'Le asignó un líder', quitar_lider: 'Le quitó un líder',
};
const CAMPOS_EXTRA = { nombre: 'nombre', lideres: 'líder', lider: 'líder', votante: 'votante', concejal: 'concejal',
  fecha_nacimiento: 'fecha de nacimiento', tipo_documento: 'tipo de documento', observaciones: 'observaciones',
  etiquetas: 'necesidades', consentimiento: 'autorización' };
const nombreCampo = (c) => (ETIQUETAS_CAMPOS[c] || CAMPOS_EXTRA[c] || String(c).replace(/_/g, ' ')).toLowerCase();

/** «Editó teléfono, dirección y 2 más» de un cambio `{accion, campos, n}` de la fila. */
export function textoCambio(c) {
  if (!c) return '';
  if (!c.accion) return 'Actualizada por una importación';
  const base = ACCIONES_CAMBIO[c.accion] || String(c.accion).replace(/_/g, ' ').replace(/^./, (l) => l.toUpperCase());
  const campos = c.accion === 'editar' && Array.isArray(c.campos) ? c.campos.map(nombreCampo) : [];
  if (!campos.length) return c.accion === 'editar' ? 'Editó la ficha' : base;
  const visibles = campos.slice(0, 3);
  return `${base} ${visibles.join(', ')}${campos.length > 3 ? ` y ${campos.length - 3} más` : ''}`;
}

/** «1 dic · 15:58» (con el año si no es el de hoy) de un instante ISO, en la hora de Colombia: los días de la barra
 * («hoy», «ayer») son los de Colombia, esté donde esté el navegador. */
export function cuandoColombia(iso, hoy = hoyColombia()) {
  const t = Date.parse(iso || '');
  if (Number.isNaN(t)) return '—';
  const local = new Date(t - ZONA_MS).toISOString();
  const dia = fecha(local.slice(0, 10));
  return `${local.startsWith(hoy.slice(0, 4)) ? dia.replace(/ \d{4}$/, '') : dia} · ${local.slice(11, 16)}`;
}

/** La celda «Registro y cambios» de una fila de Habitantes (A y K): cuándo y quién la registró y, si la fila viene de
 * un filtro de cambio, su último cambio en esas fechas; si no, su última actualización. */
export function celdaRegistro(p) {
  const cuando = (ts) => cuandoColombia(ts);
  const quien = (u) => (u ? html` · <b>${u}</b>` : '');
  const partes = [];
  if (p.creado_en) partes.push(html`<div class="reg-linea"><i class="punto-serie" style="background:${COLOR.registradas}"></i><span><span class="sec">Registrada</span> ${cuando(p.creado_en)}${quien(p.creado_por)}</span></div>`);
  const c = p.cambio;
  if (c) {
    partes.push(html`<div class="reg-linea"><i class="punto-serie" style="background:${COLOR.modificadas}"></i><span><span class="sec">Modificada</span> ${cuando(c.ts)}${quien(c.usuario)}
      <span class="reg-que">${textoCambio(c)}${c.n > 1 ? ` · ${num(c.n)} cambios` : ''}</span></span></div>`);
  } else if (p.cambio === undefined && p.actualizado_en && p.actualizado_en !== p.creado_en) {
    partes.push(html`<div class="reg-linea"><i class="punto-serie" style="background:${COLOR.modificadas}"></i><span><span class="sec">Actualizada</span> ${cuando(p.actualizado_en)}${quien(p.actualizado_por)}</span></div>`);
  }
  return partes.length ? html`<div class="registro-fila">${partes}</div>` : html`<span class="sec">—</span>`;
}

// Dos cifras con su punto de color: registradas y modificadas (el lector de pantalla las oye con su nombre)
const par = (r, m) => html`<span class="af-n" aria-hidden="true"><i style="background:${COLOR.registradas}"></i>${num(r)}<i style="background:${COLOR.modificadas}"></i>${num(m)}</span><span class="sr">: ${num(r)} registradas y ${num(m)} modificadas</span>`;
// El total de un periodo: las intervenidas, registradas + modificadas, cada una una vez (lo que lista «Intervenidas» y
// lo que trae el Excel). Es la cifra de cada chip de periodo
const QUE_ES_TOTAL = 'Intervenidas: registradas + modificadas, cada persona una sola vez. Es lo que trae el Excel';
const total = (n) => html` <b class="af-total">${num(n)}</b>`;
const leyenda = () => html`<span class="af-leyenda"><span><i style="background:${COLOR.registradas}"></i>registradas</span><span><i style="background:${COLOR.modificadas}"></i>modificadas</span></span>`;

/**
 * La barra «Registradas y modificadas» de Habitantes. Cambia en `f` (los filtros de la vista) las claves de
 * `CLAVES_CAMBIO` y llama a `alCambiar()` para que la lista se vuelva a pedir. `usuarios`: el catálogo
 * `[{id, usuario, nombre, rol}]`, para nombrar a quien viene elegido en la dirección. Devuelve `{pintar}`: la vista lo
 * llama cuando los filtros cambian por otra vía (un chip que se quita).
 */
export function barraActividad(el, { f, usuarios = [], alCambiar }) {
  let datos = null;      // la respuesta de /api/personas/actividad
  let pedido = null;     // el rango que se pidió («desde|hasta»)
  let eligiendo = false; // «Elegir fechas» abierto sin fechas todavía
  const hoy = () => datos?.hoy || hoyColombia();
  const periodo = () => periodoDe(f.cambio_desde, f.cambio_hasta, hoy());
  const activa = () => !!(f.cambio_desde || f.cambio_hasta || f.cambio_por != null);
  const nombreDe = (uid) => {
    const u = usuarios.find((x) => String(x.id) === String(uid));
    return u?.usuario || (String(uid) === '0' ? 'Administrador' : `Usuario ${uid}`);
  };

  // Lo que tenía el foco se vuelve a pintar: el foco sigue en el mismo control (teclado y lector de pantalla)
  const SELECTORES = ['periodo', 'tipo', 'por', 'af'];
  function enfocado() {
    const x = el.contains(document.activeElement) ? document.activeElement : null;
    const k = x && SELECTORES.find((c) => x.dataset[c] !== undefined);
    return k ? `[data-${k}="${CSS.escape(x.dataset[k])}"]` : null;
  }

  function pintar() {
    const foco = enfocado();
    const per = periodo();
    // «Elegir fechas» abierto: sus dos campos a la vista, aunque el rango coincida con un periodo rápido
    const fechas = eligiendo || per === 'fechas';
    const d = datos?.detalle;
    // El detalle vale si es del rango que está puesto
    const delRango = d && d.desde === (f.cambio_desde || '') && d.hasta === (f.cambio_hasta || '') ? d : null;
    const lista = delRango?.usuarios || [];
    const elegido = f.cambio_por != null ? lista.find((u) => String(u.uid) === String(f.cambio_por)) : null;
    const cifras = f.cambio_por != null ? elegido || (delRango ? { registradas: 0, modificadas: 0, las_dos: 0 } : null) : delRango;
    const personas = f.cambio_por != null && !elegido
      ? [{ uid: f.cambio_por, usuario: nombreDe(f.cambio_por), registradas: delRango ? 0 : null, modificadas: delRango ? 0 : null }, ...lista]
      : lista;
    montar(el, html`
      <div class="af-fila">
        <h2 class="af-titulo" id="af-titulo"><i style="background:${COLOR.registradas}" aria-hidden="true"></i>Registradas y <i style="background:${COLOR.modificadas}" aria-hidden="true"></i>modificadas</h2>
        <div class="af-periodos" role="group" aria-labelledby="af-titulo">
          <button type="button" class="af-chip" data-periodo="" aria-pressed="${!activa() && !fechas}">Todas las fichas</button>
          ${PERIODOS.map(([k, t]) => {
            const x = datos?.periodos?.find((y) => y.clave === k);
            return html`<button type="button" class="af-chip" data-periodo="${k}" aria-pressed="${per === k && !fechas}" title="Personas registradas o modificadas ${NOMBRE_PERIODO[k]}">${t}${x ? (x.las_dos != null ? total(x.las_dos) : par(x.registradas, x.modificadas)) : ''}</button>`;
          })}
          <button type="button" class="af-chip" data-periodo="fechas" aria-pressed="${fechas}">Elegir fechas</button>
        </div>
      </div>
      <div class="af-fila af-detalle" ${activa() || fechas ? '' : 'hidden'}>
        <div class="segmentado af-tipo" role="group" aria-label="Qué fichas mostrar">
          ${TIPOS.map(([k, t, clave]) => html`<button type="button" data-tipo="${k}" aria-pressed="${(f.cambio_tipo || '') === k}">${t}${clave && cifras?.[clave] != null ? html` <b>${num(cifras[clave])}</b>` : ''}</button>`)}
        </div>
        <span class="af-fechas" ${fechas ? '' : 'hidden'}>
          <label><span>Desde</span><input class="entrada" type="date" data-af="desde" value="${f.cambio_desde || ''}" max="${f.cambio_hasta || hoy()}"></label>
          <label><span>Hasta</span><input class="entrada" type="date" data-af="hasta" value="${f.cambio_hasta || ''}" min="${f.cambio_desde || ''}" max="${hoy()}"></label>
        </span>
        <div class="af-quien" role="group" aria-label="Quién lo hizo">
          <span class="af-rotulo">Quién</span>
          <button type="button" class="af-chip" data-por="" aria-pressed="${f.cambio_por == null}">Todo el equipo</button>
          ${personas.map((u) => html`<button type="button" class="af-chip" data-por="${u.uid}" aria-pressed="${String(f.cambio_por) === String(u.uid)}" title="${[u.nombre, nombreRol(u.rol)].filter(Boolean).join(' · ')}">${u.usuario}${u.registradas != null ? par(u.registradas, u.modificadas) : ''}</button>`)}
          ${delRango && !personas.length ? html`<span class="sec">Nadie del equipo registró ni modificó fichas en esas fechas.</span>` : ''}
        </div>
      </div>`);
    if (foco) $(foco, el)?.focus({ preventScroll: true });
  }

  /** Pide las cifras del rango puesto (por defecto, hoy). Si falla, la barra sigue sirviendo sin cifras. */
  async function cargar() {
    const clave = `${f.cambio_desde || ''}|${f.cambio_hasta || ''}`;
    if (pedido === clave) return;
    pedido = clave;
    try {
      const r = await pedirActividad(esDia(f.cambio_desde) ? f.cambio_desde : '', esDia(f.cambio_hasta) ? f.cambio_hasta : '');
      if (pedido !== clave || !el.isConnected) return;
      datos = r;
    } catch { if (pedido === clave) pedido = null; return; }
    pintar();
  }

  function cambiar() {
    pintar();
    cargar();
    alCambiar();
  }

  el.addEventListener('click', (e) => {
    const p = e.target.closest('[data-periodo]');
    if (p) {
      const k = p.dataset.periodo;
      eligiendo = k === 'fechas';
      if (!k) for (const c of CLAVES_CAMBIO) delete f[c];
      else if (k === 'fechas') {
        // Parte del rango que estaba puesto; sin uno, de hoy
        if (!f.cambio_desde && !f.cambio_hasta) Object.assign(f, { cambio_desde: hoy(), cambio_hasta: hoy() });
        cambiar();
        return;
      } else {
        const r = rangoDe(k, hoy());
        f.cambio_desde = r.desde;
        f.cambio_hasta = r.hasta;
      }
      cambiar();
      return;
    }
    const t = e.target.closest('[data-tipo]');
    if (t) {
      if (t.dataset.tipo) f.cambio_tipo = t.dataset.tipo; else delete f.cambio_tipo;
      cambiar();
      return;
    }
    const q = e.target.closest('[data-por]');
    if (q) {
      if (q.dataset.por === '') delete f.cambio_por; else f.cambio_por = q.dataset.por;
      cambiar();
    }
  });
  el.addEventListener('change', (e) => {
    const x = e.target.closest('[data-af]');
    if (!x) return;
    const [d, h] = ['desde', 'hasta'].map((k) => $(`[data-af="${k}"]`, el)?.value || '');
    // Una fecha borrada o a medio escribir no cambia nada todavía; al revés, se avisa en el propio campo
    if (!esDia(d) || !esDia(h)) return;
    if (d > h) { aviso('«Desde» no puede ser después de «Hasta».', 'error'); return; }
    f.cambio_desde = d;
    f.cambio_hasta = h;
    eligiendo = true;
    cambiar();
  });

  pintar();
  cargar();
  return { pintar: () => { pintar(); cargar(); } };
}

/** La serie de los últimos días: dos columnas finas por día (registradas y modificadas), sobre una sola escala. Cada
 * día enlaza a Habitantes con las fichas de ese día. */
function serieDias(serie) {
  const max = Math.max(1, ...serie.flatMap((s) => [s.registradas, s.modificadas]));
  const alto = (n) => (n ? Math.max(3, (n / max) * 100) : 0).toFixed(1);
  const ultimo = serie.length - 1;
  return html`<div class="serie-dias" role="group" aria-label="Fichas registradas y modificadas por día, últimos ${serie.length} días">
    <span class="serie-tope" aria-hidden="true">${num(max)}</span>
    ${serie.map((s, i) => {
      const dia = Number(s.dia.slice(8));
      const rotulo = i === 0 || dia === 1 ? fecha(s.dia).replace(/ \d{4}$/, '') : String(dia);
      return html`<a class="serie-dia" href="${enlaceActividad({ desde: s.dia, hasta: s.dia })}" data-ruta
          data-gt="${fecha(s.dia)}" data-gd="${num(s.registradas)} registradas\n${num(s.modificadas)} modificadas"
          aria-label="${fecha(s.dia)}: ${num(s.registradas)} registradas y ${num(s.modificadas)} modificadas">
        <span class="serie-barras">
          ${i === ultimo ? html`<span class="serie-valor" aria-hidden="true">${num(s.registradas)} · ${num(s.modificadas)}</span>` : ''}
          <i style="height:${alto(s.registradas)}%;background:${COLOR.registradas}"></i><i style="height:${alto(s.modificadas)}%;background:${COLOR.modificadas}"></i>
        </span>
        <span class="serie-rotulo">${rotulo}</span></a>`;
    })}
  </div>`;
}

/** La tarjeta «Actividad del equipo» del Panel: hoy, ayer, 7 y 30 días con enlaces a Habitantes (registradas,
 * modificadas y el total de intervenidas de cada periodo, que es la suma de las otras dos), la serie por día y quién
 * registró y modificó hoy. `d` es la respuesta de `pedirActividad()`. */
export function tarjetaActividad(d) {
  const hoy = d.periodos.find((p) => p.clave === 'hoy') || { registradas: 0, modificadas: 0, desde: d.hoy, hasta: d.hoy };
  const otros = d.periodos.filter((p) => p.clave !== 'hoy');
  const rotulos = Object.fromEntries(PERIODOS);
  const cifra = (p, tipo, clave) => html`<a class="act-cifra" href="${enlaceActividad({ tipo, desde: p.desde, hasta: p.hasta })}" data-ruta>
    <span class="act-n">${num(p[clave])}</span><span class="act-t"><i class="punto-serie" style="background:${COLOR[clave]}"></i>${clave}</span></a>`;
  const usuarios = d.detalle?.usuarios || [];
  return html`
    <header><h2>Actividad del equipo</h2><a class="nota" href="${enlaceActividad({ desde: hoy.desde, hasta: hoy.hasta })}" data-ruta>Ver las fichas de hoy en Habitantes</a></header>
    <div class="act-cuerpo">
      <div class="act-hoy">
        <div class="act-rotulo">Hoy · ${fecha(d.hoy)}</div>
        <div class="act-cifras">${cifra(hoy, 'creado', 'registradas')}${cifra(hoy, 'actualizado', 'modificadas')}</div>
        ${hoy.las_dos != null ? html`<a class="act-distintas" href="${enlaceActividad({ desde: hoy.desde, hasta: hoy.hasta })}" data-ruta title="${QUE_ES_TOTAL}"><b>${num(hoy.las_dos)}</b> intervenidas hoy</a>` : ''}
        <table class="act-periodos"><thead><tr><th scope="col"><span class="sr">Periodo</span></th>
            <th scope="col" class="num"><i class="punto-serie" style="background:${COLOR.registradas}" aria-hidden="true"></i><span class="sr">Registradas</span></th>
            <th scope="col" class="num"><i class="punto-serie" style="background:${COLOR.modificadas}" aria-hidden="true"></i><span class="sr">Modificadas</span></th>
            <th scope="col" class="num" title="${QUE_ES_TOTAL}">Total</th></tr></thead>
          <tbody>${otros.map((p) => html`<tr><th scope="row">${rotulos[p.clave] === 'Ayer' ? 'Ayer' : html`<span class="act-ultimos">Últimos </span>${rotulos[p.clave]}`}</th>
            <td class="num"><a href="${enlaceActividad({ tipo: 'creado', desde: p.desde, hasta: p.hasta })}" data-ruta>${num(p.registradas)}</a></td>
            <td class="num"><a href="${enlaceActividad({ tipo: 'actualizado', desde: p.desde, hasta: p.hasta })}" data-ruta>${num(p.modificadas)}</a></td>
            <td class="num">${p.las_dos != null ? html`<a href="${enlaceActividad({ desde: p.desde, hasta: p.hasta })}" data-ruta>${num(p.las_dos)}</a>` : '—'}</td></tr>`)}</tbody></table>
      </div>
      <div class="act-serie">
        <div class="act-rotulo">Por día ${leyenda()}</div>
        ${serieDias(d.serie)}
      </div>
      <div class="act-quien">
        <div class="act-rotulo">Quién, hoy</div>
        ${usuarios.length ? html`<ul class="act-lista">${usuarios.slice(0, 6).map((u) => html`<li>
            <a href="${enlaceActividad({ desde: d.detalle.desde, hasta: d.detalle.hasta, por: u.uid })}" data-ruta title="${[u.nombre, nombreRol(u.rol)].filter(Boolean).join(' · ')}">${u.usuario}</a>${par(u.registradas, u.modificadas)}</li>`)}</ul>
          ${usuarios.length > 6 ? html`<a class="nota" href="${enlaceActividad({ desde: d.detalle.desde, hasta: d.detalle.hasta })}" data-ruta>y ${num(usuarios.length - 6)} más</a>` : ''}`
          : html`<p class="sec">Todavía nadie registró ni modificó fichas hoy.</p>`}
      </div>
    </div>`;
}
