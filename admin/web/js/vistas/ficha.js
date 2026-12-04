// Ficha de un habitante (7.4): cabecera con chips, barra de acciones por rol, teléfonos con su estado, formulario por
// bloques (los campos que el rol no puede editar quedan deshabilitados), autorización, historial con los
// acercamientos, origen y cambios (A y K). El consultor ve una ficha reducida (`pintarConsultor`).
// Arriba, los datos principales (los 17 de la base general: nombre, cédula, sexo, edad, teléfono, nacimiento, correo,
// dirección, barrio o vereda, zona, tipo —concejal, líder, votante—, liderado por, perfil profesional, ocupación, estado
// civil y jefe de hogar). El tipo de persona y quién la lidera («Liderado por», con la barra para buscar al líder o
// concejal y el aviso si la capta más de uno) los ven A y K en toda la base y P en las fichas que los traen (las de su
// zona y las que registró): P marca un tipo y asigna un líder, pero no los quita. Solo A y K ven a cuántas lidera ella si
// es líder o concejal, y la traza de las reuniones: en el historial, en qué reuniones se la intervino y si asistió; en
// Cambios, cada cambio con la reunión en que se hizo (app/trazas.py).
import { api, ErrorApi, nuevaClave, puede, registrarPendiente, sesion } from '../api.js';
import { refrescarInsignias } from '../app.js';
import { marcarLlamada } from '../llamadas.js';
import { BASES, baseSegunTema, cargarMapLibre } from '../mapa3d.js';
import {
  CANALES, ESTADOS_AUTORIZACION, ESTADOS_CIVILES, ESTADOS_TELEFONO, ESTADOS_VOTACION, ETIQUETAS_CAMPOS,
  MEDIOS_AUTORIZACION, MOTIVOS_ACTUALIZACION, MOTIVOS_NO_DISPONIBLE, NIVELES, REGIMENES_SALUD, SENSIBLES, SEXOS, SITUACIONES,
  SITUACIONES_LABORALES, TENENCIAS, TIPOS_DOCUMENTO, TIPOS_PERSONA, TIPOS_TELEFONO, autorizacionDe, enlaceWhatsapp, esCelular, esUsable,
  etiquetaResultado, marcable, telefonosUsables,
} from '../modelo.js';
import {
  $, $$, aviso, avisoError, chipAbordaje, chipAutorizacion, chipPrecision, confirmar, dialogo, esMovil, fecha, fuentesVisibles,
  fechaSiEs, hayEscrito, html, icono, iniciales, insigniaFuente, insigniasFuentes, leyendaFuentes, montar, nombreFuente, num, titulo,
} from '../ui.js';
import { dialogoAcercamiento, mensajeNoContactable } from './acercamiento.js';
import {
  administra, asignaLider, buscadorLider, camposAutorizacion, camposVotacion, chipsFaltan, chipsTipo, cuerpoVotacion,
  dialogoCambiada, dialogoCompletar, elegirPunto, elegirLider, enlazarAutorizacion, enlazarEdad, enlazarVotacion, faltanDe,
  formularioNuevaPersona, leerAutorizacion, marcaTipo, opcionesLugares, rangoHora, textoCedula, ubicarConGps,
} from './comunes.js';

const TIPOS_SOLICITUD = { consulta: 'Consultar sus datos', correccion: 'Corregir sus datos', supresion: 'Borrar sus datos', revocatoria: 'Revocar la autorización', otro: 'Otra' };
// Campos numéricos y de sí o no del formulario (el resto va como texto, vacío = null)
const NUMEROS = ['edad', 'personas_hogar', 'estrato', 'lugar_id'];
const AUXILIARES = ['motivo_cambio_cedula', 'puesto', 'puesto_texto', 'municipio', 'mesa', 'votacion_verificada'];

// Menú ⋯ de cada número: [clave, texto, cuerpo del PATCH o acción, roles]
const ACCIONES_TEL = [
  ['confirmado', 'Confirmado', { estado: 'confirmado' }],
  ['no_usa', 'Ya no lo usa', { estado: 'no_usa' }],
  ['equivocado', 'Equivocado', { estado: 'equivocado' }],
  ['inexistente', 'No existe', { estado: 'inexistente' }],
  ['whatsapp', 'Tiene WhatsApp', { whatsapp: true }],
  ['no_contactar', 'No contactar', { no_contactar: true }],
  ['contactar', 'Quitar «No contactar»', { no_contactar: false }],
  ['principal', 'Hacer principal', 'principal'],
  ['corregir', 'Corregir número', 'corregir'],
  ['retirar', 'Retirar', 'retirar'],
];

export async function vistaFicha(el, { params, ir }) {
  const id = Number(params[0]);
  let p, cat;
  try {
    [p, cat] = await Promise.all([api.get(`/api/personas/${id}`), api.catalogos()]);
  } catch (e) {
    if (e instanceof ErrorApi && e.estado === 409 && e.detalle?.id) { ir(`/personas/${e.detalle.id}`, { reemplazar: true }); return; }
    if (e instanceof ErrorApi && e.codigo === 'no_contactable') throw new ErrorApi(409, mensajeNoContactable(e));
    throw e;
  }
  if (!el.isConnected) return; // mientras cargaba se pidió otra vista
  const rol = sesion.rol;
  const adm = administra();
  const esC = rol === 'consultor';
  const esP = rol === 'planillero';
  // El tipo de persona y el «Liderado por»: A y K siempre; los demás, cuando la ficha del servidor los trae (P: las de su
  // zona y las que registró). Se miran en cada pintado: `p` cambia con cada respuesta
  const traeTipo = () => adm || 'lider' in p;
  const verTipo = () => marcaTipo() && traeTipo();
  const verLiderado = () => asignaLider() && (adm || Array.isArray(p.lideres));
  let pestana = 'datos';
  let formInicial = null; // valores del formulario tal como se pintaron
  let sucio = false;
  const quitarPendiente = registrarPendiente(() => sucio);

  // ───────── Minimapa: se crea una vez (a pedido en el celular) y sobrevive a los repintados ─────────
  let mini = null, marca = null, miniCont = null, miniCoords = null, turnoMini = 0, verMapa = !esMovil();
  async function pintarMini() {
    const hueco = $('#minimapa', el);
    if (!hueco) return;
    if (p.lat == null || p.lon == null) { if (mini) { mini.remove(); mini = null; marca = null; miniCont = null; miniCoords = null; } return; }
    if (!verMapa) return;
    if (miniCont) {
      hueco.replaceWith(miniCont);
      // Mismo punto: el mapa sigue tal cual; si cambió, se mueve el marcador (no se crea otro mapa)
      if (mini && (miniCoords?.[0] !== p.lon || miniCoords?.[1] !== p.lat)) {
        marca?.setLngLat([p.lon, p.lat]);
        mini.jumpTo({ center: [p.lon, p.lat] });
        miniCoords = [p.lon, p.lat];
      }
      mini?.resize();
      return;
    }
    const turno = ++turnoMini;
    const maplibregl = await cargarMapLibre();
    if (turno !== turnoMini || !el.isConnected) return;
    const actual = $('#minimapa', el);
    if (!actual) return;
    actual.replaceChildren();
    miniCont = actual;
    miniCoords = [p.lon, p.lat];
    mini = new maplibregl.Map({ container: actual, style: BASES[baseSegunTema()], center: miniCoords,
      zoom: p.geo_precision === 'vereda' ? 13 : 16.2, pitch: 45, attributionControl: { compact: true }, cooperativeGestures: true });
    marca = new maplibregl.Marker({ color: '#e3141b' }).setLngLat(miniCoords).addTo(mini);
  }

  // ───────── Valores del formulario ─────────
  function leerForm() {
    const f = $('#f-datos', el);
    if (!f) return null;
    const v = {};
    for (const x of f.elements) if (x.name && !x.name.startsWith('aut_')) v[x.name] = x.type === 'checkbox' ? x.checked : x.value;
    for (const b of $$('[data-et]', f)) v['et:' + b.dataset.et] = b.getAttribute('aria-pressed');
    return v;
  }
  const ed = (k) => !Array.isArray(p.editables) || p.editables.includes(k);
  const alternosDe = (k) => {
    const lista = (p.alternos || []).filter((a) => a.campo === k && a.valor != null && String(a.valor) !== String(p[k] ?? '')).slice(-2);
    if (!lista.length || !ed(k)) return '';
    return html`${lista.map((a) => html`<small class="alterno">Otra fuente dice: <b>${fechaSiEs(String(a.valor))}</b>${insigniaFuente(a.fuente, { conNombre: true })}
      <button type="button" class="btn fantasma chico" data-usar-alterno="${k}" data-valor="${String(a.valor)}">Usar este</button></small>`)}`;
  };
  // La fuente del dato junto a su etiqueta: solo A y K reciben `procedencia`; un campo vacío no lleva insignia
  const insigniaCampo = (k) => {
    if (!adm || p[k] == null || p[k] === '') return '';
    const cruce = k === 'cedula' && p.cedula_origen === 'cruce'
      ? html`<span class="marca-cruce" title="La cédula llegó por un cruce de nombres con otra base">por cruce</span>` : '';
    return html`${insigniaFuente(p.procedencia?.[k]?.fuente)}${cruce}`;
  };
  const entrada = (k, t, { tipo = 'text', min = null, max = null, modo = null, ancho = false, valor = p[k], ayuda = '', largo = null } = {}) => html`<label class="campo${ancho ? ' ancho' : ''}" data-campo="${k}"><span>${t}${insigniaCampo(k)}</span>
    <input name="${k}" type="${tipo}" value="${valor ?? ''}" ${min != null ? html`min="${min}"` : ''} ${max != null ? html`max="${max}"` : ''} ${modo ? html`inputmode="${modo}"` : ''} ${largo ? html`maxlength="${largo}"` : ''} ${ed(k) ? '' : 'disabled'}>
    ${ayuda ? html`<small class="nota">${ayuda}</small>` : ''}${alternosDe(k)}</label>`;
  const selector = (k, t, opciones, { valor = p[k], nombre = k, editable = ed(k), corto = false } = {}) => {
    const v = valor == null ? '' : String(valor);
    const conocido = v === '' || opciones.some(([o]) => String(o) === v);
    return html`<label class="campo" data-campo="${k}"><span>${t}${insigniaCampo(k)}</span><select name="${nombre}" data-guardado="${conocido ? '' : v}" ${editable ? '' : 'disabled'} ${corto ? html`data-chip-corto` : ''}>
      ${opciones.map(([o, tx]) => html`<option value="${o}" ${String(o) === v ? 'selected' : ''}>${tx}</option>`)}</select>${alternosDe(k)}</label>`;
  };
  const lista = (arr) => [['', '—'], ...arr.map((x) => [x, x])];

  // ───────── Pintado ─────────
  function pintar({ conservar = true } = {}) {
    if (esC) { pintarConsultor(); return; }
    // Lo cambiado y no guardado sobrevive a las acciones que vuelven a pintar la ficha (nota, ubicación, teléfonos)
    const ahora = conservar ? leerForm() : null;
    // La edad calculada con la fecha no es algo escrito: no se devuelve (si no, al borrar luego la fecha quedaría esa
    // edad como si la hubieran declarado); `enlazarEdad` la vuelve a calcular con la fecha que se vea
    const edadCalculada = !!$('#f-datos [name="edad"]', el)?.dataset.calculada;
    const pendientes = ahora && formInicial ? Object.entries(ahora)
      .filter(([k, v]) => formInicial[k] !== v && !(k === 'edad' && edadCalculada)) : [];
    // Persona que no autorizó: P solo ve lo mínimo y solo puede registrar una autorización nueva o una solicitud
    if (p.consentimiento === 'no' && !adm) { pintarNoAutorizo(); return; }
    // Los campos propios activos y, para A y K, también los inactivos que esta persona tiene llenos (se corrigen o vacían)
    const campos = (cat.campos || []).filter((c) => c.activo || (adm && (p.extra?.[c.clave] ?? '') !== ''));
    const grupos = { necesidad: 'Necesidades', interes: 'Grupo poblacional e intereses', rol: 'Rol en la comunidad' };
    const tiene = new Set((p.etiquetas || []).map((e) => e.id));
    const aut = autorizacionDe(p);
    const v = p.votacion || (p.puesto_votacion || p.mesa ? { puesto_texto: p.puesto_votacion, mesa: p.mesa } : {});
    const eventos = eventosHistorial();
    const nTab = (n) => (n ? ` (${n})` : '');
    // En el celular los bloques van plegados, pero el que la persona abrió sigue abierto al volver a pintar la ficha
    // (registrar una visita, asignar un líder, «No la dio»…): si se cerrara, el campo que estaba editando desaparecería
    const abiertos = new Set($$('#f-datos details[data-bloque]', el).filter((d) => d.open).map((d) => d.dataset.bloque));
    const abierto = (k) => !esMovil() || abiertos.has(k);

    montar(el, html`
      <div class="miga"><a href="/personas" data-ruta>Habitantes</a> › Ficha ${p.id}</div>
      <div class="cabecera">
        <div class="perfil">
          <div class="avatar">${iniciales(p.nombre)}</div>
          <div><h1 class="nombre-ficha">${p.nombre}</h1>${chipsCabecera()}</div>
        </div>
        <div class="acciones">
          <div class="anillo" style="--p:${Number(p.completitud) || 0}" title="Completitud del perfil"><span>${Number(p.completitud) || 0}%</span></div>
          ${adm ? html`<button class="btn en-menu" id="unir">Unir con otra ficha</button><button class="btn peligro en-menu" id="suprimir">${icono('basura')} Eliminar</button>
            <button class="btn mas-ficha" id="mas-ficha" aria-haspopup="dialog" aria-label="Más acciones de la ficha">${icono('puntos')}</button>` : ''}
        </div>
      </div>
      ${bloqueSeguimiento()}
      ${(p.coincidencias || []).length && adm ? html`<div class="aviso-legal" style="margin-bottom:16px">Posible misma persona que ${p.coincidencias.map((c) => html`<a href="/personas/${c.otro_id}" data-ruta>${c.otro_nombre}</a>${c.puntaje != null ? ` (${Math.round(c.puntaje * 100)} %)` : ''} `)} — <a href="/calidad?p=coincidencias&persona=${p.id}" data-ruta data-revisar-coincidencias>revisar</a></div>` : ''}
      ${barraAcciones()}
      <div class="ficha">
        <div class="tarjeta principal-ficha">
          <div class="pestanas" role="tablist">
            ${[['datos', 'Datos'], ['historial', `Historial${nTab(eventos.length)}`], ...(adm ? [['origen', 'Origen'], ['cambios', 'Cambios']] : [])]
              .map(([k, t]) => html`<button role="tab" data-tab="${k}" aria-selected="${pestana === k}">${t}</button>`)}
          </div>
          <div data-panel="datos" ${pestana === 'datos' ? '' : 'hidden'}>
            <form id="f-datos" novalidate>
              <details class="bloque" open><summary>Datos principales</summary><div class="form">
                ${entrada('nombre', 'Nombre completo', { ancho: true, largo: 160 })}
                ${selector('tipo_documento', 'Tipo de documento', [['', '—'], ...Object.entries(TIPOS_DOCUMENTO)], { corto: true })}
                ${entrada('cedula', 'Cédula (número de documento)', { modo: 'numeric', largo: 15 })}
                ${adm && p.cedula ? html`<label class="campo" data-motivo-cedula hidden><span>Motivo del cambio (opcional)</span><input name="motivo_cambio_cedula" maxlength="200"></label>` : ''}
                <label class="casilla"><input type="checkbox" name="cedula_verificada" ${p.cedula_verificada ? 'checked' : ''} ${ed('cedula_verificada') ? '' : 'disabled'}> Vi el documento</label>
                ${noDisponible('cedula', 'No la dio')}
                ${adm && (p.cedulas_anteriores || []).length ? html`<div class="campo ancho cedulas-anteriores"><span>Cédulas anteriores</span><div class="chips">${p.cedulas_anteriores.map((c) => html`<span class="chip borde">${c}<button type="button" class="btn fantasma chico" data-quitar-cedula="${c}" aria-label="Quitar la cédula anterior ${c}">✕</button></span>`)}</div></div>` : ''}
                ${selector('sexo', 'Sexo', [['', '—'], ...Object.entries(SEXOS)])}
                ${entrada('edad', 'Edad', { tipo: 'number', min: 0, max: 120, modo: 'numeric', ayuda: 'Con la fecha de nacimiento se calcula sola' + (p.edad != null && p.edad_ref ? `. Sin ella, la declarada el ${fecha(p.edad_ref)}` : '') })}
                <div class="campo"><span>Teléfono</span><b class="valor-fijo">${p.telefono || '—'}</b><small class="nota">Se agregan y se marcan en la tarjeta «Teléfonos».</small></div>
                ${entrada('fecha_nacimiento', 'Fecha de nacimiento', { tipo: 'date' })}
                ${entrada('correo', 'Correo electrónico', { modo: 'email', largo: 120 })}
                ${entrada('direccion', 'Dirección', { ancho: true, largo: 240 })}
                <label class="campo" data-campo="lugar_id"><span>Barrio o vereda</span><select name="lugar_id" ${ed('lugar_id') ? '' : 'disabled'}>${opcionesLugares(cat, p.lugar_id)}</select></label>
                <div class="campo"><span>Zona urbana o rural</span><b class="valor-fijo">${p.zona === 'urbana' ? 'Urbana (casco)' : p.zona === 'rural' ? 'Rural' : '—'}</b><small class="nota">Sale del barrio o vereda.</small></div>
                <div class="fila-botones ancho"><button type="button" class="btn chico" data-gps>${icono('gps')} Estoy en su casa</button><button type="button" class="btn chico" data-ver-mapa>${icono('mapa')} Ver en el mapa</button></div>
                ${verTipo() ? html`<div class="grupo-campo ancho"><span class="titulo-campo">Tipo de persona</span>
                  <div class="opciones-radio">${Object.entries(TIPOS_PERSONA).map(([k, t]) => html`<label class="chip opcion"><input type="checkbox" name="${k}" ${p[k] ? 'checked' : ''} ${ed(k) && (adm || p[k] !== true) ? '' : 'disabled'}> ${t}${insigniaCampo(k)}</label>`)}</div>
                  ${adm ? '' : html`<small class="nota">Un tipo marcado solo lo quita el administrador o el coordinador.</small>`}</div>` : ''}
                ${verLiderado() ? html`<div class="grupo-campo ancho liderado-por"><span class="titulo-campo">Liderado por</span>${lideradoPor()}</div>` : ''}
                ${entrada('perfil_profesional', 'Perfil profesional', { largo: 160 })}
                ${entrada('ocupacion', 'Ocupación', { largo: 120 })}
                ${selector('estado_civil', 'Estado civil', lista(ESTADOS_CIVILES))}
                ${selector('jefe_hogar', 'Jefe de hogar', [['', '—'], ['si', 'Sí'], ['no', 'No']], { valor: p.jefe_hogar == null ? '' : p.jefe_hogar ? 'si' : 'no' })}
              </div></details>
              <details class="bloque" data-bloque="votacion" ${abierto('votacion') ? 'open' : ''}><summary>Votación ${v.estado ? html`<span class="chip ${v.estado === 'verificado' ? 'verde' : v.estado === 'por_confirmar' ? 'ambar' : 'borde'}">${ESTADOS_VOTACION[v.estado] || v.estado}</span>` : ''}${adm && (v.puesto_id || v.puesto_texto || v.mesa || v.donde) ? insigniaFuente(v.fuente || p.procedencia?.votacion?.fuente) : ''}</summary><div class="form">
                ${camposVotacion(cat, v)}
                ${noDisponible('puesto', 'No sabe')}
                ${cat.enlace_consulta_puesto ? html`<a class="btn chico" href="${cat.enlace_consulta_puesto}" target="_blank" rel="noopener noreferrer">Consultar en la Registraduría ↗</a>` : ''}
                <label class="casilla ancho"><input type="checkbox" name="votacion_verificada" ${v.estado === 'verificado' && v.fuente === 'titular' ? 'checked' : ''} ${ed('votacion_verificada') ? '' : 'disabled'}> Verificado en la Registraduría con el titular</label>
              </div></details>
              <details class="bloque" data-bloque="mas" ${abierto('mas') ? 'open' : ''}><summary>Más datos</summary><div class="form">
                ${selector('nivel_educativo', 'Nivel educativo', lista(NIVELES))}
                ${selector('situacion_laboral', 'Situación laboral', lista(SITUACIONES_LABORALES))}
                ${entrada('personas_hogar', 'Personas en el hogar', { tipo: 'number', min: 0, max: 40, modo: 'numeric' })}
                ${selector('tenencia_vivienda', 'Tenencia de la vivienda', lista(TENENCIAS))}
                ${selector('estrato', 'Estrato', [['', '—'], ...['0', '1', '2', '3', '4', '5', '6'].map((x) => [x, x])])}
                ${selector('regimen_salud', 'Régimen de salud', lista(REGIMENES_SALUD))}
              </div></details>
              <details class="bloque" data-bloque="autorizacion" ${abierto('autorizacion') ? 'open' : ''} id="bloque-autorizacion"><summary>Autorización ${chipAutorizacion(p, { conCanales: false })}</summary>
                <div class="datos">
                  <div><span>Estado</span><b>${ESTADOS_AUTORIZACION[aut.estado] || aut.estado}</b></div>
                  <div><span>Medio</span><b>${MEDIOS_AUTORIZACION[aut.medio] || aut.medio || '—'}</b></div>
                  <div><span>Canales</span><b>${(aut.canales || []).map((c) => CANALES[c] || c).join(', ') || (aut.estado === 'si' ? 'Ninguno' : '—')}</b></div>
                  <div><span>Habilita el contacto</span><b>${aut.habilitado == null ? '—' : aut.habilitado ? 'Sí' : 'No (falta confirmarla)'}</b></div>
                  ${adm ? html`<div><span>Fecha</span><b>${fecha(aut.fecha)}</b></div>` : ''}
                </div>
                ${adm ? html`<div class="form" style="margin-top:12px">${entrada('consentimiento_fecha', 'Fecha de la autorización', { tipo: 'date', valor: p.consentimiento_fecha })}</div>
                  <button type="button" class="btn chico fantasma" data-ver-autorizaciones>Ver historial de autorizaciones</button><div id="historial-aut"></div>` : ''}
                <div class="registrar-autorizacion">${camposAutorizacion(cat, { obligatoria: false, estados: adm ? ['si', 'no', 'revocada', 'pendiente'] : ['si', 'no', 'revocada'] })}
                  <button type="button" class="btn oscuro" data-registrar-autorizacion>Registrar autorización</button></div>
              </details>
              ${cat.sensibles_activos || (adm && (p.sensibles_registrados || []).length) ? bloqueSensibles() : ''}
              <details class="bloque" data-bloque="necesidades" ${abierto('necesidades') ? 'open' : ''}><summary>Necesidades, intereses y roles</summary>
                ${Object.entries(grupos).map(([g, t]) => {
                  const ets = (cat.etiquetas || []).filter((e) => e.grupo === g);
                  return ets.length ? html`<div class="campo" style="margin-top:12px"><span>${t}</span><div class="chips">
                    ${ets.map((e) => html`<button type="button" class="chip" data-et="${e.id}" aria-pressed="${tiene.has(e.id)}" ${ed('etiquetas') ? '' : 'disabled'}>${e.nombre}</button>`)}</div></div>` : '';
                })}
                <div class="form" style="margin-top:12px">
                  ${campos.map((c) => campoPropio(c))}
                  <label class="campo ancho"><span>Observaciones</span><textarea name="observaciones" maxlength="4000" ${ed('observaciones') ? '' : 'disabled'}>${p.observaciones ?? ''}</textarea></label>
                </div>
              </details>
              <div class="guardar-ficha">
                <span class="sec" id="estado-form"></span>
                <button class="btn primario" type="submit">Guardar cambios</button>
              </div>
            </form>
          </div>
          <div data-panel="historial" ${pestana === 'historial' ? '' : 'hidden'}>
            <div class="fila-botones" style="margin-bottom:14px">
              ${puede('acercamientos.registrar') ? html`<button class="btn primario" data-registrar>${icono('acercamiento')} Registrar acercamiento</button>` : ''}
              ${puede('personas.notas') ? html`<button class="btn" data-abrir-nota>Nota interna</button>` : ''}
            </div>
            <form id="f-nota" class="nota-interna" hidden><input class="entrada" name="texto" placeholder="Nota interna (la ve el equipo, no el titular)…" required maxlength="4000"><button class="btn oscuro">Anotar</button></form>
            ${lineaTiempo(eventos)}
          </div>
          ${adm ? html`<div data-panel="origen" ${pestana === 'origen' ? '' : 'hidden'}>${panelOrigen()}</div>
            <div data-panel="cambios" ${pestana === 'cambios' ? '' : 'hidden'}>${panelCambios()}</div>` : ''}
        </div>
        <div class="lateral-ficha">
          <section class="tarjeta contacto-ficha">
            <header><h2>Teléfonos</h2>${p.abordaje !== undefined ? chipAbordaje(p.abordaje) : ''}</header>
            ${listaTelefonos()}
            <div class="datos" style="margin-top:12px;grid-template-columns:1fr 1fr">
              <div><span>Correo</span><b>${p.correo || '—'}</b></div>
              <div><span>Último contacto</span><b>${fecha(p.ultimo_contacto)}</b></div>
              ${p.edad_efectiva != null || p.rango_edad ? html`<div><span>Edad</span><b>${p.edad_efectiva ?? p.rango_edad}${p.sexo ? ' · ' + (SEXOS[p.sexo] || p.sexo) : ''}</b></div>` : ''}
              <div><span>Reuniones</span><b>${num((p.reuniones || []).length)}</b></div>
            </div>
          </section>
          ${adm ? tarjetaLideres() : asignaLider() && (p.lider || p.concejal) ? tarjetaLiderado() : ''}
          ${adm ? tarjetaSeguimiento() : ''}
          <section class="tarjeta">
            <header><h2>Ubicación</h2>${chipPrecision(p.geo_precision)}</header>
            ${p.lat != null && verMapa ? html`<div class="minimapa" id="minimapa"></div>`
              : p.lat != null ? html`<button class="btn chico" data-ver-mapa>${icono('mapa')} Ver en el mapa</button>` : html`<div class="minimapa vacio-mapa" id="minimapa"><div class="vacio">Sin coordenada</div></div>`}
            <div class="datos" style="margin-top:12px;grid-template-columns:1fr">
              ${p.direccion_norm ? html`<div><span>Dirección normalizada</span><b>${p.direccion_norm}</b></div>` : ''}
              <div><span>Lugar</span><b>${p.lugar_nombre ? titulo(p.lugar_nombre) + (p.lugar_tipo ? ' · ' + p.lugar_tipo.replace('_', ' ') : '') : (p.lugar_texto ? titulo(p.lugar_texto) + ' (no reconocido)' : '—')}</b></div>
              ${p.geo_fuente === 'gps' ? html`<div><span>Ubicada con GPS</span><b>±${num(p.precision_m)} m</b></div>` : ''}
            </div>
            <div class="fila-botones" style="margin-top:12px">
              ${puede('personas.ubicar') ? html`<button class="btn chico" data-gps>${icono('gps')} Estoy en su casa</button><button class="btn chico" id="ubicar">Ajustar en el mapa</button>` : ''}
              ${p.geo_manual && puede('personas.ubicar') ? html`<button class="btn chico fantasma" id="automatica">Volver a la automática</button>` : ''}
            </div>
          </section>
        </div>
      </div>`);
    vigilarBarra();
    montarBuscadorLider(); // solo si se pintó «Liderado por»
    formInicial = leerForm();
    sucio = false;
    // Un dato guardado que su campo no puede mostrar (una fecha que no existe, como 1985-02-30, o una opción que ya no
    // está en la lista) se ve vacío: se dice cuál es. Al guardar otros cambios no se borra, porque solo se envía lo cambiado
    for (const x of $$('#f-datos input', el)) {
      const guardado = x.getAttribute('value');
      if (!guardado || x.value || x.type === 'checkbox') continue;
      notaGuardado(x, guardado, 'que no es válido');
    }
    for (const s of $$('#f-datos select[data-guardado]', el)) {
      if (s.dataset.guardado) notaGuardado(s, s.dataset.guardado, 'que no está en la lista');
    }
    if (!formInicial) { pintarMini(); return; }
    const f = $('#f-datos', el);
    if (pendientes.length) {
      for (const [k, val] of pendientes) {
        if (k.startsWith('et:')) { $(`[data-et="${k.slice(3)}"]`, f)?.setAttribute('aria-pressed', val); continue; }
        const x = f.elements.namedItem(k);
        // Una <select> también tiene `length` (sus opciones): solo se salta un grupo de radios. Antes se saltaban las
        // listas y lo cambiado en Sexo, Barrio, Estado civil, Puesto… se perdía al volver a pintar la ficha
        if (!x || x instanceof RadioNodeList) continue;
        x[x.type === 'checkbox' ? 'checked' : 'value'] = val;
      }
      // Lo que se muestra según otro campo, con los valores devueltos: el puesto (¿cuál?, municipio, mesa) y el motivo
      // del cambio de cédula
      if (pendientes.some(([k]) => k === 'puesto') && f.puesto) f.puesto.dispatchEvent(new Event('change', { bubbles: true }));
      const mot = $('[data-motivo-cedula]', f);
      if (mot) mot.hidden = (f.cedula?.value.trim() ?? '') === String(p.cedula ?? '');
      marcarSucio();
    }
    // Después de leer el formulario (la edad calculada no cuenta como un cambio) y de devolverle lo no guardado (la edad
    // sale de la fecha que se ve, no de la guardada): al borrar la fecha vuelve la edad declarada
    enlazarEdad(f);
    pintarMini();
  }

  function notaGuardado(x, guardado, porque) {
    const n = document.createElement('small');
    n.className = 'nota';
    n.textContent = `Valor guardado: ${guardado}, ${porque}. Se conserva mientras no cambie este campo.`;
    x.after(n);
  }
  function marcarSucio() {
    sucio = true;
    const e = $('#estado-form', el);
    if (e) e.textContent = 'Cambios sin guardar';
  }

  function chipsCabecera() {
    const ced = textoCedula(p.cedula ? { cedula_ult3: String(p.cedula).slice(-3), tipo_documento: p.tipo_documento } : p);
    const sit = p.situacion?.estado && p.situacion.estado !== 'activa' ? p.situacion : null;
    return html`<div class="chips" style="margin-top:8px">
      ${ced ? html`<span class="chip">${ced}${p.cedula_verificada ? ' ✓' : ''}</span>` : html`<span class="chip ambar">Sin cédula</span>`}
      ${p.abordaje !== undefined ? chipAbordaje(p.abordaje) : ''}
      ${chipAutorizacion(p)}
      ${p.menor ? html`<span class="chip rojo">Menor de edad</span>` : ''}
      ${p.requiere_actualizacion ? html`<span class="chip ambar">Pendiente de actualizar</span>` : ''}
      ${sit ? html`<span class="chip rojo">${SITUACIONES[sit.estado] || sit.estado}${sit.confirmada ? '' : ' (sin confirmar)'}</span>` : ''}
      ${adm ? insigniasFuentes(p.fuentes, { conNombre: true }) : ''}
      ${traeTipo() ? html`${chipsTipo(p)}${(p.lideres || []).length > 1 ? html`<span class="chip ambar" title="Más de un líder la está captando">${num(p.lideres.length)} líderes</span>` : ''}` : ''}
      ${adm ? html`${(p.listas || []).map((l) => html`<span class="chip azul">${l}</span>`)}` : ''}
    </div>`;
  }

  // Pendiente de actualizar (con la nota del consultor arriba), avisos del servidor y lo que falta
  function bloqueSeguimiento() {
    const ra = p.requiere_actualizacion;
    const avisos = (p.avisos || []).map((a) => (typeof a === 'string' ? a : a?.mensaje)).filter(Boolean);
    const faltan = faltanDe(p);
    return html`${ra ? html`<div class="aviso-legal pendiente-actualizar"><b>Pendiente de actualizar · ${MOTIVOS_ACTUALIZACION[ra.motivo] || ra.motivo || ''}</b>
        ${ra.nota ? html`<p class="nota-consultor">«${ra.nota}»</p>` : ''}<small class="sec">${ra.usuario ? `Pedido por ${ra.usuario}` : ''}${ra.ts ? ` · ${fecha(ra.ts, true)}` : ''}</small>
        ${puede('personas.editar') ? html`<div><button class="btn chico oscuro" data-atendido>Marcar como atendido</button></div>` : ''}</div>` : ''}
      ${avisos.length ? html`<div class="aviso-legal avisos-ficha">${avisos.map((a) => html`<div>${a}</div>`)}</div>` : ''}
      ${faltan.length ? html`<div class="faltan-ficha"><span class="sec">Faltan:</span> ${chipsFaltan(faltan)}</div>` : ''}`;
  }

  // Barra de acciones por rol, fija abajo en el celular: P visita y completa; C llama y registra; A y K, todo. Van de la
  // más a la menos usada: en una pantalla angosta las últimas pasan a «Más» (`acomodarBarra`). Cada una dice su ícono
  // (`data-icono`) para repetirse en ese diálogo
  function barraAcciones() {
    const usables = telefonosUsables(p);
    const t0 = usables[0];
    const llamar = (adm || esC) && t0;
    const b = [];
    if (llamar) {
      b.push(html`<a class="btn" href="tel:${marcable(t0.numero)}" data-llamar="0" data-canal="llamada" data-icono="telefono">${icono('telefono')}<span>Llamar</span></a>`);
      const cel = usables.findIndex((t) => esCelular(t.numero));
      if (cel >= 0) b.push(html`<a class="btn" href="${enlaceWhatsapp(usables[cel].numero)}" target="_blank" rel="noopener noreferrer" data-llamar="${cel}" data-canal="whatsapp" data-icono="whatsapp">${icono('whatsapp')}<span>WhatsApp</span></a>`);
    }
    if (puede('acercamientos.registrar')) b.push(html`<button class="btn primario" data-registrar data-icono="acercamiento">${icono('acercamiento')}<span>${esP ? 'Registrar visita' : 'Registrar'}</span></button>`);
    if (puede('personas.editar')) b.push(html`<button class="btn" data-completar data-icono="completar">${icono('completar')}<span>Completar</span></button>`);
    if (puede('personas.crear')) b.push(html`<button class="btn" data-hogar data-icono="hogar">${icono('hogar')}<span>Nueva en este hogar</span></button>`);
    if (puede('personas.ubicar')) b.push(html`<button class="btn" data-gps data-icono="gps">${icono('gps')}<span>Estoy en su casa</span></button>`);
    return b.length ? html`<nav class="barra-acciones" aria-label="Acciones">${b}<button type="button" class="btn mas-acciones" data-mas-acciones aria-haspopup="dialog" hidden>${icono('puntos')}<span>Más</span></button></nav>` : '';
  }

  // En el celular la barra va fija abajo en una sola fila y no siempre caben todas: sin desplazarla de costado (nadie
  // sabría que hay más), las que no caben se esconden desde la última y se ofrecen en «Más». La principal («Registrar»)
  // se esconde al final y la primera nunca. En escritorio la barra se envuelve y nunca desborda: se ven todas. Se mide
  // de nuevo cada vez que cambia su ancho (girar el celular)
  const obsBarra = typeof ResizeObserver === 'function' ? new ResizeObserver(() => acomodarBarra()) : null;
  function acomodarBarra() {
    const nav = $('.barra-acciones', el);
    if (!nav) return;
    const mas = $('.mas-acciones', nav);
    const acciones = [...nav.children].filter((x) => x !== mas);
    for (const a of acciones) a.hidden = false;
    mas.hidden = true;
    const cabe = () => nav.scrollWidth <= nav.clientWidth + 1;
    if (cabe()) return;
    mas.hidden = false;
    const resto = acciones.slice(1).reverse();
    for (const a of [...resto.filter((x) => !x.matches('.primario')), ...resto.filter((x) => x.matches('.primario'))]) {
      if (cabe()) break;
      a.hidden = true;
    }
  }
  function vigilarBarra() {
    obsBarra?.disconnect();
    const nav = $('.barra-acciones', el);
    if (!nav) return;
    acomodarBarra();
    obsBarra?.observe(nav);
  }
  // «Más»: las acciones que no cupieron. Cada botón del diálogo toca la acción escondida de la barra, así llamar o
  // escribir por WhatsApp siguen anotando la llamada y cada acción hace exactamente lo mismo que en la barra
  function masAcciones() {
    const nav = $('.barra-acciones', el);
    const ocultas = nav ? [...nav.children].filter((x) => x.hidden && !x.matches('.mas-acciones')) : [];
    if (!ocultas.length) return;
    const { el: d, cerrar } = dialogo({
      titulo: 'Más acciones',
      cuerpo: html`<div class="lista-mas-acciones">${ocultas.map((x, i) => html`<button type="button" class="btn" data-otra-accion="${i}">${icono(x.dataset.icono)}<span>${x.textContent.trim()}</span></button>`)}</div>`,
    });
    d.addEventListener('click', (e) => {
      const b = e.target.closest('[data-otra-accion]');
      if (!b) return;
      const accion = ocultas[Number(b.dataset.otraAccion)];
      cerrar();
      if (accion?.isConnected) accion.click();
    });
  }

  // Cabecera en el celular: «Unir con otra ficha» y «Eliminar» (destructivo) no quedan como botones grandes bajo el
  // nombre, donde cae el pulgar, sino en el menú ⋯
  function masFicha() {
    const { el: d, cerrar } = dialogo({
      titulo: 'Más acciones de la ficha',
      cuerpo: html`<div class="lista-mas-acciones"><button type="button" class="btn" data-ficha="unir">Unir con otra ficha</button>
        <button type="button" class="btn peligro" data-ficha="suprimir">${icono('basura')}<span>Eliminar</span></button></div>`,
    });
    d.addEventListener('click', (e) => {
      const b = e.target.closest('[data-ficha]');
      if (!b) return;
      cerrar();
      if (b.dataset.ficha === 'unir') unir(); else eliminar();
    });
  }

  function noDisponible(campo, texto) {
    if (!puede('personas.no_disponible')) return '';
    const nd = p.no_disponible?.[campo];
    if (nd) return html`<span class="chip borde no-disponible">${MOTIVOS_NO_DISPONIBLE[nd.motivo] || nd.motivo || texto} <button type="button" class="btn fantasma chico" data-nd-quitar="${campo}" aria-label="Quitar">✕</button></span>`;
    const vacio = campo === 'cedula' ? !p.cedula : !(p.votacion?.puesto_id || p.votacion?.puesto_texto || p.votacion?.donde);
    return vacio ? html`<button type="button" class="btn chico fantasma" data-nd="${campo}" data-motivo="${campo === 'cedula' ? 'no_la_dio' : 'no_sabe'}">${texto}</button>` : '';
  }

  function campoPropio(c) {
    const val = p.extra?.[c.clave] ?? '';
    const nombre = `extra.${c.clave}`;
    const dis = ed('extra') ? '' : 'disabled';
    const etiqueta = c.activo === false ? `${c.etiqueta} (inactivo)` : c.etiqueta;
    if (c.tipo === 'opcion') return html`<label class="campo"><span>${etiqueta}</span><select name="${nombre}" ${dis}><option value="">—</option>${(c.opciones || []).map((o) => html`<option ${o === val ? 'selected' : ''}>${o}</option>`)}</select></label>`;
    if (c.tipo === 'si_no') return html`<label class="campo"><span>${etiqueta}</span><select name="${nombre}" ${dis}><option value="">—</option><option ${val === 'Sí' ? 'selected' : ''}>Sí</option><option ${val === 'No' ? 'selected' : ''}>No</option></select></label>`;
    // step="any": los números propios pueden tener decimales (hectáreas, metros)
    if (c.tipo === 'numero') return html`<label class="campo"><span>${etiqueta}</span><input name="${nombre}" value="${val}" type="number" step="any" inputmode="decimal" ${dis}></label>`;
    return html`<label class="campo"><span>${etiqueta}</span><input name="${nombre}" value="${val}" type="${c.tipo === 'fecha' ? 'date' : 'text'}" ${dis}></label>`;
  }

  // Datos sensibles: con el ajuste activo, quien edita la ficha elige el valor de cualquier categoría, sin una
  // autorización por categoría (la persona autorizó el tratamiento de sus datos); los valores no vienen en la ficha.
  // Quien dijo «No autoriza» no recibe datos sensibles (su «no» los borró), ni un menor de edad (Ley 1581, art. 7). A y
  // K borran un valor guardado («Borrar el dato»). Con el ajuste apagado, A y K solo ven los guardados: «Ver valores» y
  // «Borrar el dato»
  function bloqueSensibles() {
    const activos = !!cat.sensibles_activos;
    const noAutorizo = p.consentimiento === 'no';
    const poner = activos && !noAutorizo && !p.menor;
    const registrados = p.sensibles_registrados || [];
    return html`<details class="bloque" data-bloque="sensibles"><summary>Datos sensibles</summary>
      <p class="sec">${!activos ? 'Desactivados: solo puede ver o borrar los guardados.' : noAutorizo ? 'No autorizó el tratamiento de sus datos: no se registran datos sensibles.' : p.menor ? `Es menor de edad: no se registran datos sensibles.${adm && registrados.length ? ' Si la edad es correcta, borre los que tiene guardados.' : ''}` : 'Los valores no se muestran en la ficha.'}</p>
      <div class="form">${Object.entries(SENSIBLES).filter(([k]) => activos || registrados.includes(k)).map(([k, s]) => {
        const borrar = adm && registrados.includes(k);
        return html`<label class="campo"><span>${s.etiqueta}${registrados.includes(k) ? ' · registrado' : ''}</span>
        <select name="sens_${k}" ${(poner || borrar) && ed('sensibles') ? '' : 'disabled'}><option value="">Sin cambio</option>${poner ? s.valores.map((x) => html`<option>${x}</option>`) : ''}${borrar ? html`<option value="-">Borrar el dato</option>` : ''}</select></label>`;
      })}</div>
      ${adm && registrados.length ? html`<button type="button" class="btn chico" data-ver-sensibles>Ver valores (queda registrado)</button><div id="valores-sensibles"></div>` : ''}
    </details>`;
  }

  function eventosHistorial() {
    return [
      ...(p.acercamientos || []).map((a) => ({ f: a.ts || a.fecha, tipo: 'acercamiento', a,
        t: `${CANALES[a.canal] || a.canal} · ${etiquetaResultado(a.resultado, a.canal)}`,
        m: [a.usuario, a.telefono ? '···' + String(a.telefono).slice(-4) : null, a.proximo ? `volver el ${fecha(a.proximo)}` : null, a.nota].filter(Boolean).join(' · ') })),
      ...(p.reuniones || []).map((r) => ({ f: r.fecha, tipo: 'reunion', t: `Asistió a «${r.titulo}»`, m: [r.lugar_texto, r.rol, r.nota].filter(Boolean).join(' · '), href: `/reuniones/${r.id}` })),
      // Lo que se le hizo en cada reunión (solo A y K): con hora, para ver si se la intervino ese día
      ...(p.intervenciones || []).map((r) => ({ f: r.ultima, tipo: 'reunion', intervencion: true,
        t: `Intervenida en «${r.titulo}»`, href: `/reuniones/${r.id}`, asistio: r.asistio,
        m: [`${num(r.cambios)} ${r.cambios === 1 ? 'cambio' : 'cambios'} (${(r.acciones || []).map((a) => a.replace(/_/g, ' ')).join(', ')})`,
          r.hora ? `reunión de ${rangoHora(r)}` : null].filter(Boolean).join(' · ') })),
      ...(p.notas || []).map((n) => ({ f: n.creado_en, tipo: 'nota', t: n.texto, m: `${n.autor || ''}${n.reunion ? ' · en ' + n.reunion : ''}`, nota: n.id, autor: n.autor_uid })),
      ...(p.tramites || []).map((t) => ({ f: t.fecha, tipo: 'tramite', t: titulo(t.tipo || 'Trámite'), m: [t.ficha && 'Ficha ' + t.ficha, t.direccion].filter(Boolean).join(' · ') })),
    ].sort((a, b) => String(b.f || '').localeCompare(String(a.f || '')));
  }

  function lineaTiempo(eventos) {
    const propio = (e) => adm || (e.autor != null && e.autor === sesion.uid);
    const anulable = (a) => !a.anulado && !a.auto && (adm || (a.uid === sesion.uid && Date.now() - new Date(a.ts).getTime() < 24 * 3600 * 1000));
    return eventos.length ? html`<div class="linea-tiempo">${eventos.map((e) => html`<div class="ev ${e.a?.anulado ? 'anulado' : ''}"><span class="punto ${e.tipo}"></span><div>
      <div class="t">${e.href ? html`<a href="${e.href}" data-ruta>${e.t}</a>` : e.t}${e.a?.anulado ? html` <span class="chip">Anulado</span>` : ''}${e.intervencion ? (e.asistio ? html` <span class="chip verde">Asistió</span>` : html` <span class="chip ambar" title="Se le hizo algo durante la reunión, pero no está registrada como asistente">Sin asistencia registrada</span>`) : ''}</div>
      <div class="m">${fecha(e.f, e.tipo === 'nota' || e.tipo === 'acercamiento' || e.intervencion)}${e.m ? ' · ' + e.m : ''}
        ${e.nota && propio(e) ? html`<button class="btn fantasma chico" data-borrar-nota="${e.nota}">Borrar</button>` : ''}
        ${e.a && anulable(e.a) ? html`<button class="btn fantasma chico" data-anular="${e.a.id}">Anular</button>` : ''}</div></div></div>`)}</div>`
      : html`<div class="vacio"><b>Sin historial</b>Registre un acercamiento, su asistencia a una reunión o una nota.</div>`;
  }

  function panelOrigen() {
    const alt = p.alternos || [];
    const proc = Object.entries(p.procedencia || {});
    return html`${leyendaFuentes(fuentesVisibles(true))}
      ${alt.length ? html`<h3 class="sub-origen">Otros valores (${alt.length})</h3><div class="envoltura-tabla"><table class="tabla"><thead><tr><th>Dato</th><th>Valor</th><th>Fuente</th><th>Fecha</th></tr></thead>
        <tbody>${alt.slice().reverse().map((a) => html`<tr style="cursor:default"><td>${ETIQUETAS_CAMPOS[a.campo] || a.campo}</td><td>${typeof a.valor === 'object' ? JSON.stringify(a.valor) : fechaSiEs(String(a.valor))}</td><td>${insigniaFuente(a.fuente, { conNombre: true }) || '—'}</td><td>${fecha(a.ts)}</td></tr>`)}</tbody></table></div>` : ''}
      ${proc.length ? html`<h3 class="sub-origen">Procedencia de cada dato</h3><div class="datos">${proc.map(([k, x]) => html`<div><span>${ETIQUETAS_CAMPOS[k] || k.replace(/_/g, ' ')}</span><b>${insigniaFuente(x?.fuente, { conNombre: true }) || '—'}<small class="fecha-fuente">${fecha(x?.ts)}</small></b></div>`)}</div>` : ''}
      ${(p.origen || []).map((o) => html`<h3 class="sub-origen">${insigniaFuente(o.fuente)}${nombreFuente(o.fuente) || 'Sin fuente'}</h3><div class="datos">
        ${Object.entries(o.datos || {}).filter(([k]) => k !== 'extra').map(([k, val]) => html`<div><span>${k.replace(/_/g, ' ')}</span><b>${Array.isArray(val) ? val.join(', ') : fechaSiEs(String(val ?? ''))}</b></div>`)}</div>`)}
      <h3 class="sub-origen">Trámites (${(p.tramites || []).length})</h3>
      ${(p.tramites || []).length ? html`<div class="envoltura-tabla"><table class="tabla"><thead><tr><th>Fecha</th><th>Trámite</th><th>Ficha</th><th>Dirección</th><th>Teléfono</th></tr></thead>
        <tbody>${p.tramites.map((t) => html`<tr style="cursor:default"><td>${fecha(t.fecha)}</td><td>${titulo(t.tipo || '')}</td><td class="sec">${t.ficha}</td><td>${t.direccion}</td><td>${(t.telefono || '').replace(/;/g, ', ')}</td></tr>`)}</tbody></table></div>`
        : html`<p class="sec">No aparece en la base de trámites.</p>`}`;
  }

  // ───────── Líderes: quién la lidera (A y K, y P en las de su zona) y a quiénes lidera (A y K) ─────────
  // «Liderado por» en los datos principales: los líderes o concejales que la trajeron y la barra para buscar otro. Solo
  // A y K quitan uno (✕) y abren su ficha: para P el nombre va como texto, porque el líder puede ser de otra zona; «por
  // …» sale solo si llega quién lo asignó (a P no le llega)
  function lideradoPor() {
    const ls = p.lideres || [];
    return html`${ls.length ? html`${ls.map((l) => html`<div class="lider-asignado"><div class="q">${adm ? html`<a href="/personas/${l.id}" data-ruta>${l.nombre}</a>` : html`<b>${l.nombre}</b>`}
          ${l.tipo ? html`<span class="chip ${l.tipo === 'concejal' ? 'azul' : 'rojo'}">${TIPOS_PERSONA[l.tipo]}</span>` : ''}
          <small class="sec">${[l.asignado_en ? 'desde ' + fecha(l.asignado_en) : null, l.asignado_por ? 'por ' + l.asignado_por : null, l.marcado === false ? 'ya no marcado como líder ni concejal' : null].filter(Boolean).join(' · ')}</small></div>
        ${adm ? html`<button type="button" class="btn chico fantasma" data-quitar-lider="${l.id}" aria-label="Quitar a ${l.nombre} como líder">✕</button>` : ''}</div>`)}
      ${ls.length > 1 ? html`<p class="aviso-legal" style="margin:8px 0 0">Más de un líder la está captando.</p>` : ''}`
      : html`<p class="sec" style="margin:0 0 6px">Sin líder ni concejal asignado.</p>`}
      <div id="buscador-lider-ficha" style="margin-top:8px"></div>`;
  }
  // La barra se monta después de pintar: elegir un líder lo asigna en el momento (no espera a «Guardar cambios»)
  function montarBuscadorLider() {
    const caja = $('#buscador-lider-ficha', el);
    if (!caja) return;
    buscadorLider(caja, {
      persona: p.nombre,
      excluir: () => [id, ...(p.lideres || []).map((x) => x.id)],
      alElegir: async (l) => {
        try { p = await api.post(`/api/personas/${id}/lideres`, { lider_id: l.id }); pintar({ conservar: true }); aviso(`${titulo(l.nombre)} asignado`); } catch (err) { avisoError(err); }
      },
    });
  }
  // La tarjeta lateral (A y K): a cuántas personas lidera (solo si lidera a alguien o está marcada como líder o concejal)
  function tarjetaLideres() {
    const ls = p.lideres || [];
    const tr = p.traidas;
    if (!tr && !p.lider && !p.concejal) return '';
    return html`<section class="tarjeta lideres-ficha">
      <header><h2>${p.concejal ? 'Concejal' : 'Líder'}</h2>${ls.length > 1 ? html`<span class="chip ambar">Captada por ${num(ls.length)}</span>` : ''}</header>
      <div class="datos" style="grid-template-columns:1fr 1fr">
        <div><span>Lidera</span><b>${tr?.total ? html`<a href="/personas?lider_id=${p.id}" data-ruta>${num(tr.total)}</a>` : '0'}</b></div>
        <div><span>Votantes</span><b>${tr?.total ? html`<a href="/personas?lider_id=${p.id}&tipo=votante" data-ruta>Ver</a>` : '0'}</b></div>
        <div><span>También con otro líder</span><b>${tr?.compartidas ? html`<a href="/personas?lider_id=${p.id}&varios_lideres=1" data-ruta>${num(tr.compartidas)}</a>` : '0'}</b></div>
      </div>
      <div class="fila-botones" style="margin-top:10px"><button class="btn chico" data-nuevo-liderado>${icono('mas')} Registrar votante liderado</button></div>
    </section>`;
  }
  // Para P, en la ficha de un líder o concejal: solo el atajo para registrar a alguien que trajo, sin conteos ni enlaces
  // a los filtros por líder (son de A y K)
  function tarjetaLiderado() {
    return html`<section class="tarjeta atajo-liderado">
      <header><h2>${p.concejal ? 'Concejal' : 'Líder'}</h2></header>
      <div class="fila-botones"><button class="btn chico" data-nuevo-liderado>${icono('mas')} Registrar votante liderado</button></div>
    </section>`;
  }

  // Seguimiento (A y K): la situación (activa, fallecida, ya no vive en Yondó; sale de listas y colas sin borrar nada)
  // y «Pedir actualización», con las rutas de siempre. Lo que reportan P y C llega «sin confirmar»: aquí se confirma
  function tarjetaSeguimiento() {
    const sit = p.situacion?.estado || 'activa';
    const sinConfirmar = sit !== 'activa' && p.situacion?.confirmada === false;
    return html`<section class="tarjeta seguimiento-ficha">
      <header><h2>Seguimiento</h2></header>
      <div class="datos" style="grid-template-columns:1fr"><div><span>Situación</span><b>${SITUACIONES[sit] || sit}${sinConfirmar ? ' (sin confirmar)' : ''}</b></div></div>
      <div class="fila-botones" style="margin-top:10px">
        ${sinConfirmar ? html`<button class="btn chico oscuro" data-situacion="${sit}">Confirmar</button>` : ''}
        ${Object.keys(SITUACIONES).filter((k) => k !== sit).map((k) => html`<button class="btn chico" data-situacion="${k}">${k === 'activa' ? 'Volver a activa' : SITUACIONES[k]}</button>`)}
        ${p.requiere_actualizacion ? '' : html`<button class="btn chico" data-pedir-act>Pedir actualización</button>`}
      </div>
    </section>`;
  }

  function panelCambios() {
    const h = p.historial || [];
    return h.length ? html`<div class="linea-tiempo">${h.map((x) => html`<div class="ev"><span class="punto"></span><div>
      <div class="t">${x.usuario || 'sistema'} · ${String(x.accion || '').replace(/_/g, ' ')}</div><div class="m">${fecha(x.ts, true)}</div>
      ${(x.reuniones || []).length ? html`<div class="chips" style="margin-top:4px">${x.reuniones.map((r) => html`<a class="chip ${r.durante ? 'verde' : 'borde'}" href="/reuniones/${r.id}" data-ruta title="${r.durante ? 'Hecho mientras la reunión estaba en curso' : 'Hecho desde la pantalla de la reunión, fuera de su horario'}">${r.durante ? 'Durante' : 'Desde'} «${r.titulo}»${r.hora ? ` · ${rangoHora(r)}` : ''}</a>`)}</div>` : ''}
      ${x.detalle ? html`<pre class="detalle-cambio">${resumenDetalle(x.detalle)}</pre>` : ''}</div></div>`)}</div>`
      : html`<p class="sec">Sin cambios registrados.</p>`;
  }

  // ───────── Teléfonos ─────────
  function listaTelefonos() {
    const tels = Array.isArray(p.telefonos) ? p.telefonos : telefonosUsables(p);
    const usables = telefonosUsables(p);
    const llama = adm || esC;
    return html`<div class="telefonos">${tels.length ? tels.map((t) => {
      const i = usables.findIndex((u) => u.numero === t.numero);
      const usable = esUsable(t);
      return html`<div class="tel ${usable ? '' : 'no-usable'}" data-numero="${t.numero}">
        <div class="tel-num"><b>${t.numero}</b>
          <span class="chip borde">${TIPOS_TELEFONO[t.tipo] || (esCelular(t.numero) ? 'Celular' : 'Fijo')}</span>
          <span class="chip tel-estado estado-${t.estado || 'sin_verificar'}">${ESTADOS_TELEFONO[t.estado || 'sin_verificar']}</span>
          ${t.whatsapp ? html`<span class="chip verde">WhatsApp</span>` : ''}${t.no_contactar ? html`<span class="chip rojo">No contactar</span>` : ''}
          ${insigniasFuentes(t.fuentes)}</div>
        <div class="tel-acciones">
          ${llama && usable && i >= 0 ? html`<a class="btn chico" href="tel:${marcable(t.numero)}" data-llamar="${i}" data-canal="llamada" aria-label="Llamar al ${t.numero}">${icono('telefono')}</a>` : ''}
          ${llama && usable && i >= 0 && esCelular(t.numero) ? html`<a class="btn chico" href="${enlaceWhatsapp(t.numero)}" target="_blank" rel="noopener noreferrer" data-llamar="${i}" data-canal="whatsapp" aria-label="WhatsApp al ${t.numero}">${icono('whatsapp')}</a>` : ''}
          ${puede('personas.telefonos') && Array.isArray(p.telefonos) ? html`<button class="btn chico fantasma" data-menu-tel="${t.numero}" aria-label="Más acciones del ${t.numero}">${icono('puntos')}</button>` : ''}
        </div></div>`;
    }) : html`<p class="sec">Sin teléfono.</p>`}</div>
    ${puede('personas.telefonos') ? html`<button class="btn chico" data-agregar-tel>${icono('mas')} Agregar número</button>` : ''}`;
  }

  async function menuTelefono(numero) {
    const t = (p.telefonos || []).find((x) => x.numero === numero);
    if (!t) return;
    const visibles = ACCIONES_TEL.filter(([k]) => {
      if (k === 'principal') return puede('personas.editar') && !esC;
      if (k === 'corregir' || k === 'retirar') return adm && t.estado !== 'retirado';
      if (k === 'whatsapp') return esCelular(numero) && !t.whatsapp;
      if (k === 'no_contactar') return !t.no_contactar;
      if (k === 'contactar') return t.no_contactar && !esC;
      return t.estado !== k;
    });
    const { el: d, cerrar } = dialogo({
      titulo: `Número ${numero}`,
      cuerpo: html`<div class="lista-acciones-tel">${visibles.map(([k, tx]) => html`<button class="btn ${k === 'retirar' ? 'peligro' : ''}" data-accion-tel="${k}">${tx}</button>`)}</div>
        <label class="campo" style="margin-top:12px"><span>Nota (opcional)</span><input name="nota" maxlength="300" placeholder="Por ejemplo: contestó la hermana"></label>`,
      sucio: hayEscrito,
    });
    d.addEventListener('click', async (e) => {
      const b = e.target.closest('[data-accion-tel]');
      if (!b) return;
      const [, , accion] = ACCIONES_TEL.find(([k]) => k === b.dataset.accionTel);
      if (accion === 'corregir') { cerrar(); corregirNumero(numero); return; }
      const nota = $('[name="nota"]', d).value.trim() || undefined;
      const n = encodeURIComponent(numero);
      b.disabled = true;
      try {
        if (accion === 'principal') p = await api.post(`/api/personas/${id}/telefonos/${n}/principal`, {});
        else if (accion === 'retirar') {
          if (!await confirmar(`¿Retirar el ${numero}? No se borra: queda en la ficha como retirado.`, { si: 'Retirar', peligro: true })) { b.disabled = false; return; }
          p = await api.del(`/api/personas/${id}/telefonos/${n}`);
        } else p = await api.patch(`/api/personas/${id}/telefonos/${n}`, { ...accion, nota });
        cerrar();
        aviso('Número actualizado');
        pintar();
      } catch (err) { avisoError(err); b.disabled = false; }
    });
  }

  // «Corregir número» (A y K): el número bien escrito toma el lugar del mal escrito, que queda retirado
  function corregirNumero(numero) {
    const { el: d, cerrar } = dialogo({
      titulo: 'Corregir número',
      cuerpo: html`<form class="form una-columna" id="f-corregir">
        <label class="campo"><span>Número correcto *</span><input name="numero" inputmode="tel" required maxlength="40" autocomplete="off" value="${numero}"></label>
        <small class="nota">El ${numero} queda retirado.</small>
      </form>`,
      pie: html`<button class="btn" data-cerrar>Cancelar</button><button class="btn primario" id="g-corregir">Guardar</button>`,
      sucio: hayEscrito,
    });
    const f = $('#f-corregir', d);
    const enviar = async () => {
      if (!f.reportValidity()) return;
      const b = $('#g-corregir', d);
      b.disabled = true;
      try {
        // Los dos números van en el cuerpo, no en la dirección (queda en los registros del servidor)
        p = await api.post(`/api/personas/${id}/telefonos/corregir`, { anterior: numero, numero: f.numero.value.trim() });
        cerrar(); aviso('Número corregido'); pintar();
      } catch (err) { avisoError(err); b.disabled = false; }
    };
    $('#g-corregir', d).addEventListener('click', enviar);
    f.addEventListener('submit', (e) => { e.preventDefault(); enviar(); });
  }

  function agregarTelefono() {
    let clave = nuevaClave();
    const { el: d, cerrar } = dialogo({
      titulo: 'Agregar número',
      cuerpo: html`<form class="form una-columna" id="f-tel">
        <label class="campo"><span>Número *</span><input name="numero" inputmode="tel" required maxlength="40" autocomplete="off" placeholder="300 111 2233"></label>
        <label class="casilla"><input type="checkbox" name="whatsapp"> Tiene WhatsApp</label>
        <label class="casilla"><input type="checkbox" name="confirmado"> El titular confirmó que es suyo</label>
        <label class="casilla"><input type="checkbox" name="principal"> Usarlo primero (principal)</label>
        ${telefonosUsables(p).length ? html`<label class="casilla"><input type="checkbox" name="anterior_no_usa"> El número anterior ya no lo usa</label>` : ''}
        <label class="campo"><span>Nota</span><input name="nota" maxlength="300"></label>
      </form>`,
      pie: html`<button class="btn" data-cerrar>Cancelar</button><button class="btn primario" id="g-tel">Agregar</button>`,
      sucio: hayEscrito,
    });
    const f = $('#f-tel', d);
    const enviar = async () => {
      if (!f.reportValidity()) return;
      const b = $('#g-tel', d);
      b.disabled = true;
      const cuerpo = { numero: f.numero.value.trim(), whatsapp: f.whatsapp.checked || undefined, confirmado: f.confirmado.checked || undefined,
        principal: f.principal.checked || undefined, anterior_no_usa: f.anterior_no_usa?.checked || undefined, nota: f.nota.value.trim() || undefined };
      try {
        p = await api.post(`/api/personas/${id}/telefonos`, cuerpo, { clave });
        cerrar(); aviso('Número agregado'); pintar();
      } catch (err) {
        if (err instanceof ErrorApi && err.estado < 500) clave = nuevaClave();
        avisoError(err); b.disabled = false;
      }
    };
    $('#g-tel', d).addEventListener('click', enviar);
    f.addEventListener('submit', (e) => { e.preventDefault(); enviar(); });
  }

  // ───────── Vistas reducidas ─────────

  // Persona que no autorizó (P): lo mínimo, para no duplicarla; solo una autorización nueva con evidencia o una solicitud
  function pintarNoAutorizo() {
    montar(el, html`<div class="miga"><a href="/personas" data-ruta>Habitantes</a> › Ficha ${p.id}</div>
      <div class="cabecera"><div class="perfil"><div class="avatar">${iniciales(p.nombre)}</div><div><h1 class="nombre-ficha">${p.nombre}</h1>
        <div class="chips" style="margin-top:8px">${p.cedula_ult3 ? html`<span class="chip">CC ···${p.cedula_ult3}</span>` : ''}${chipAutorizacion(p)}${p.lugar ? html`<span class="chip borde">${titulo(p.lugar)}</span>` : ''}</div></div></div></div>
      <div class="tarjeta">
        <p><b>Esta persona no autorizó el tratamiento de sus datos.</b> No se le contacta ni se editan sus datos. Si el titular cambió de opinión, registre su autorización con la evidencia.</p>
        <form id="f-aut-no">${camposAutorizacion(cat, { obligatoria: true, estados: ['si'] })}</form>
        <div class="fila-botones"><button class="btn oscuro" data-registrar-autorizacion>Registrar autorización</button><button class="btn" data-solicitud>Solicitud del titular</button></div>
      </div>`);
    enlazarAutorizacion($('#f-aut-no', el));
  }

  // Ficha del consultor: encabezado, teléfonos usables, abordaje, autorización, puesto, lo que falta y sus acercamientos
  function pintarConsultor() {
    const usables = telefonosUsables(p);
    const faltan = faltanDe(p);
    const puesto = p.votacion?.puesto_nombre ?? p.puesto_nombre ?? p.puesto_votacion ?? null;
    montar(el, html`<div class="miga"><a href="/trabajo" data-ruta>Mi trabajo</a> › ${titulo(p.nombre || '')}</div>
      <div class="cabecera"><div class="perfil"><div class="avatar">${iniciales(p.nombre)}</div><div><h1 class="nombre-ficha">${p.nombre}</h1>
        <div class="sub">${[p.rango_edad && `${p.rango_edad} años`, SEXOS[p.sexo], titulo(p.lugar_nombre || p.lugar || ''), p.zona === 'rural' ? 'Rural' : p.zona === 'urbana' ? 'Casco urbano' : ''].filter(Boolean).join(' · ')}</div>
        <div class="chips" style="margin-top:8px">${p.cedula_ult3 ? html`<span class="chip">CC ···${p.cedula_ult3}</span>` : html`<span class="chip ambar">Sin cédula</span>`}
          ${chipAbordaje(p.abordaje)}${chipAutorizacion(p)}${p.requiere_actualizacion ? html`<span class="chip ambar">Pendiente de actualizar</span>` : ''}
          ${p.situacion?.estado && p.situacion.estado !== 'activa' ? html`<span class="chip rojo">${SITUACIONES[p.situacion.estado] || p.situacion.estado}</span>` : ''}</div></div></div></div>
      ${barraAcciones()}
      <div class="rejilla r-12">
        <section class="tarjeta c-6 contacto-ficha"><header><h2>Teléfonos</h2></header>${listaTelefonos()}</section>
        <section class="tarjeta c-6"><h2>Datos</h2><div class="datos">
          <div><span>Puesto de votación</span><b>${puesto ? titulo(puesto) : '—'}</b></div>
          <div><span>Faltan</span><b>${faltan.length ? chipsFaltan(faltan) : 'Nada'}</b></div>
          ${p.en_curso?.hasta ? html`<div><span>A su cargo hasta</span><b>${fecha(p.en_curso.hasta, true)}</b></div>` : ''}</div>
          <div class="fila-botones" style="margin-top:14px">
            <button class="btn primario" data-registrar>${icono('acercamiento')} Registrar</button>
            <button class="btn" data-pedir-actualizacion>Pedir actualización de datos</button>
            <button class="btn" data-solicitud>Solicitud del titular</button>
          </div></section>
        <section class="tarjeta c-12"><h2>Acercamientos</h2>${lineaTiempo(eventosHistorial())}</section>
      </div>`);
    vigilarBarra();
  }

  async function recargar() {
    p = await api.get(`/api/personas/${id}`);
    pintar({ conservar: false });
  }

  // ───────── Acciones ─────────
  async function registrar(op = {}) {
    const r = await dialogoAcercamiento(p, { ...op, alDeshacer: (f) => { if (f) { p = f; pintar(); } else recargar().catch(avisoError); } });
    if (r && r.id) { p = r; pintar(); refrescarInsignias(); }
  }

  function solicitud() {
    const { el: d, cerrar } = dialogo({
      titulo: 'Solicitud del titular',
      cuerpo: html`<form class="form una-columna" id="f-sol">
        <p class="sec">Lo que el titular pide sobre sus datos: queda con su plazo legal para que el administrador responda.</p>
        <label class="campo"><span>¿Qué pide?</span><select name="tipo">${Object.entries(TIPOS_SOLICITUD).map(([k, t]) => html`<option value="${k}">${t}</option>`)}</select></label>
        <label class="campo"><span>Canal</span><select name="canal">${['llamada', 'whatsapp', 'sms', 'visita', 'correo', 'otro'].map((c) => html`<option value="${c}" ${c === (esC ? 'llamada' : 'visita') ? 'selected' : ''}>${CANALES[c] || c}</option>`)}</select></label>
        <label class="campo"><span>Descripción *</span><textarea name="descripcion" required maxlength="2000"></textarea><small class="nota-sensibles">No anote salud, política, religión ni otros datos sensibles.</small></label>
      </form>`,
      pie: html`<button class="btn" data-cerrar>Cancelar</button><button class="btn primario" id="g-sol">Registrar solicitud</button>`,
      sucio: hayEscrito,
    });
    const f = $('#f-sol', d);
    let clave = nuevaClave();
    $('#g-sol', d).addEventListener('click', async (e) => {
      if (!f.reportValidity()) return;
      e.currentTarget.disabled = true;
      try {
        const r = await api.post('/api/solicitudes', { persona_id: id, tipo: f.tipo.value, canal: f.canal.value, descripcion: f.descripcion.value.trim() }, { clave });
        cerrar();
        aviso(`Solicitud registrada${r?.vence ? `: vence el ${fecha(r.vence)}` : ''}`, 'ok', 6000);
      } catch (err) { if (err instanceof ErrorApi && err.estado < 500) clave = nuevaClave(); avisoError(err); e.currentTarget.disabled = false; }
    });
  }

  async function marcarAtendido() {
    const { el: d, cerrar, listo } = dialogo({
      titulo: 'Marcar como atendido',
      cuerpo: html`<label class="campo"><span>¿Qué se actualizó?</span><textarea name="nota" maxlength="1000" placeholder="Se confirmó la dirección y el celular nuevo"></textarea></label>`,
      pie: html`<button class="btn" data-cerrar>Cancelar</button><button class="btn primario" data-ok>Marcar como atendido</button>`,
      sucio: hayEscrito,
    });
    d.querySelector('[data-ok]').addEventListener('click', () => cerrar($('[name="nota"]', d).value.trim()));
    const nota = await listo;
    if (nota === null || nota === undefined) return;
    try { p = await api.post(`/api/personas/${id}/actualizacion`, { nota }); aviso('Marcada como atendida'); pintar(); refrescarInsignias(); } catch (err) { avisoError(err); }
  }

  async function registrarAutorizacion(boton) {
    const caja = boton.closest('form') || boton.closest('.tarjeta') || el;
    // Devolverle el «sí» a quien dijo «no» sigue con todos los pasos, también para el planillero
    const { aut, error } = leerAutorizacion(caja, { estricta: p.consentimiento === 'no' });
    if (!aut) { aviso('Elija qué respondió el titular', 'error'); return; }
    if (error) { aviso(error, 'error'); return; }
    boton.disabled = true;
    try {
      p = await api.post(`/api/personas/${id}/autorizacion`, aut, { clave: nuevaClave() });
      aviso('Autorización registrada');
      pintar();
    } catch (err) { avisoError(err); boton.disabled = false; }
  }

  async function ponerNoDisponible(campo, motivo, quitar = false) {
    try {
      p = await api.post(`/api/personas/${id}/no-disponible`, quitar ? { campo, quitar: true } : { campo, motivo });
      pintar();
    } catch (err) { avisoError(err); }
  }

  el.addEventListener('click', async (e) => {
    const tab = e.target.closest('[data-tab]');
    if (tab) {
      // Cambiar de pestaña no vuelve a pintar: lo escrito y no guardado sigue en el formulario
      pestana = tab.dataset.tab;
      for (const b of $$('[data-tab]', el)) b.setAttribute('aria-selected', b === tab);
      for (const panel of $$('[data-panel]', el)) panel.hidden = panel.dataset.panel !== pestana;
      tab.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      return;
    }
    const et = e.target.closest('[data-et]');
    if (et && !et.disabled) { et.setAttribute('aria-pressed', et.getAttribute('aria-pressed') !== 'true'); marcarSucio(); return; }
    const ll = e.target.closest('[data-llamar]');
    if (ll) {
      // Llamar o escribir: se anota la llamada (sin número ni nombre) para la franja «Llamada sin registrar»
      marcarLlamada({ pid: id, indice: Number(ll.dataset.llamar), canal: ll.dataset.canal });
      if (esC) api.post(`/api/trabajo/tomar/${id}`, undefined, { keepalive: true }).catch(() => {});
      return; // el enlace sigue su curso (tel: o WhatsApp)
    }
    if (e.target.closest('[data-nuevo-liderado]')) {
      // Un votante nuevo que lidera esta persona: el alta llega con ella elegida en «Liderado por»
      formularioNuevaPersona({ cat, prellenado: { tipo: 'votante' }, lideres: [{ id: p.id, nombre: p.nombre, tipo: p.concejal ? 'concejal' : 'lider' }],
        alCrear: (n) => ir(`/personas/${n.id}`) });
      return;
    }
    if (e.target.closest('[data-asignar-lider]')) {
      // El líder se elige entre las fichas marcadas como líder; la ficha vuelve con la lista al día
      const l = await elegirLider({ excluir: [id, ...(p.lideres || []).map((x) => x.id)], persona: p.nombre });
      if (!l) return;
      try { p = await api.post(`/api/personas/${id}/lideres`, { lider_id: l.id }); pintar({ conservar: true }); aviso('Líder asignado'); } catch (err) { avisoError(err); }
      return;
    }
    const ql = e.target.closest('[data-quitar-lider]');
    if (ql) {
      if (!adm) return; // quitar un líder es de A y K (el servidor también lo niega)
      const l = (p.lideres || []).find((x) => String(x.id) === ql.dataset.quitarLider);
      if (!await confirmar(`¿Quitar a ${l?.nombre || 'este líder'} como líder de ${p.nombre}?`, { si: 'Quitar' })) return;
      try { p = await api.del(`/api/personas/${id}/lideres/${ql.dataset.quitarLider}`); pintar({ conservar: true }); aviso('Líder quitado'); } catch (err) { avisoError(err); }
      return;
    }
    if (e.target.closest('[data-registrar]')) return registrar(esP ? { canal: 'visita' } : {});
    if (e.target.closest('[data-pedir-actualizacion]')) return registrar({ resultado: 'actualizo_datos', pedirActualizacion: true });
    if (e.target.closest('[data-solicitud]')) return solicitud();
    if (e.target.closest('[data-completar]')) {
      const r = await dialogoCompletar(p, cat);
      if (r?.ficha?.id) { p = r.ficha; pintar(); }
      return;
    }
    if (e.target.closest('[data-hogar]')) {
      formularioNuevaPersona({ cat, hogar: { nombre: p.nombre, direccion: p.direccion, lugar_id: p.lugar_id, ficha: p.ficha ?? p.tramites?.[0]?.ficha ?? null, lat: p.lat, lon: p.lon },
        alCrear: (n) => ir(`/personas/${n.id}`) });
      return;
    }
    if (e.target.closest('[data-gps]')) {
      const r = await ubicarConGps(id);
      if (r?.id) { p = r; pintar(); }
      return;
    }
    if (e.target.closest('[data-ver-mapa]')) {
      verMapa = true;
      if (p.lat == null) { aviso('Esta persona todavía no tiene ubicación', 'error'); return; }
      pintar();
      $('#minimapa', el)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
      return;
    }
    if (e.target.closest('[data-atendido]')) return marcarAtendido();
    const rab = e.target.closest('[data-registrar-autorizacion]');
    if (rab) return registrarAutorizacion(rab);
    const nd = e.target.closest('[data-nd]');
    if (nd) return ponerNoDisponible(nd.dataset.nd, nd.dataset.motivo);
    const ndq = e.target.closest('[data-nd-quitar]');
    if (ndq) return ponerNoDisponible(ndq.dataset.ndQuitar, null, true);
    const mt = e.target.closest('[data-menu-tel]');
    if (mt) return menuTelefono(mt.dataset.menuTel);
    if (e.target.closest('[data-agregar-tel]')) return agregarTelefono();
    if (e.target.closest('[data-abrir-nota]')) { const f = $('#f-nota', el); f.hidden = !f.hidden; if (!f.hidden) f.texto.focus(); return; }
    const alt = e.target.closest('[data-usar-alterno]');
    if (alt) {
      const k = alt.dataset.usarAlterno;
      return guardarCambios({ [k]: NUMEROS.includes(k) ? Number(alt.dataset.valor) : alt.dataset.valor, base: { [k]: p[k] ?? null } });
    }
    const an = e.target.closest('[data-anular]');
    if (an) {
      if (!await confirmar('¿Anular este registro? No se borra: queda anulado en el historial.', { si: 'Anular', peligro: true })) return;
      try { const r = await api.post(`/api/acercamientos/${an.dataset.anular}/anular`, { motivo: 'Anulado desde la ficha' }); if (r?.id) p = r; else p = await api.get(`/api/personas/${id}`); pintar(); } catch (err) { avisoError(err); }
      return;
    }
    if (e.target.closest('[data-ver-autorizaciones]')) {
      try {
        const evs = await api.get(`/api/personas/${id}/autorizaciones`);
        const lista = Array.isArray(evs) ? evs : evs?.filas || [];
        montar($('#historial-aut', el), lista.length ? html`<div class="linea-tiempo">${lista.map((a) => html`<div class="ev"><span class="punto"></span><div>
          <div class="t">${ESTADOS_AUTORIZACION[a.estado] || a.estado} · ${MEDIOS_AUTORIZACION[a.medio] || a.medio || ''}</div>
          <div class="m">${fecha(a.ts, true)} · ${a.usuario || ''}${a.evidencia ? ' · ' + a.evidencia : ''}${(a.canales || []).length ? ' · ' + a.canales.map((c) => CANALES[c] || c).join(', ') : ''}</div></div></div>`)}</div>`
          : html`<p class="sec">Sin eventos registrados.</p>`);
      } catch (err) { avisoError(err); }
      return;
    }
    if (e.target.closest('[data-ver-sensibles]')) {
      try {
        // La respuesta es {sensibles: {categoría: valor}, autorizados}: se muestran los valores, no el envoltorio
        const s = await api.get(`/api/personas/${id}/sensibles`);
        montar($('#valores-sensibles', el), html`<div class="datos">${Object.entries(s?.sensibles || {}).map(([k, val]) => html`<div><span>${SENSIBLES[k]?.etiqueta || k}</span><b>${String(val ?? '—')}</b></div>`)}</div>`);
      } catch (err) { avisoError(err); }
      return;
    }
    const bn = e.target.closest('[data-borrar-nota]');
    if (bn && await confirmar('¿Borrar esta nota?', { si: 'Borrar', peligro: true })) {
      try { p = await api.del(`/api/personas/${id}/notas/${bn.dataset.borrarNota}`); pintar(); } catch (err) { avisoError(err); }
      return;
    }
    if (e.target.closest('#ubicar')) {
      const punto = await elegirPunto({ inicial: p.lat != null ? [p.lon, p.lat] : null, titulo: `Ubicar a ${titulo(p.nombre)}` });
      if (!punto) return;
      try { p = await api.put(`/api/personas/${id}/ubicacion`, { lon: punto[0], lat: punto[1] }); aviso('Ubicación guardada'); pintar(); } catch (err) { avisoError(err); }
      return;
    }
    if (e.target.closest('#automatica')) {
      try { p = await api.del(`/api/personas/${id}/ubicacion`); pintar(); } catch (err) { avisoError(err); }
      return;
    }
    const qc = e.target.closest('[data-quitar-cedula]');
    if (qc) {
      if (!adm) return; // quitar una cédula anterior es de A y K (el servidor también lo niega)
      const c = qc.dataset.quitarCedula;
      if (!await confirmar(`¿Quitar la cédula anterior ${c}? Queda libre para otra ficha.`, { si: 'Quitar', peligro: true })) return;
      try { p = await api.post(`/api/personas/${id}/cedulas-anteriores/quitar`, { cedula: c }); aviso('Cédula anterior quitada'); pintar(); } catch (err) { avisoError(err); }
      return;
    }
    const st = e.target.closest('[data-situacion]');
    if (st) return cambiarSituacion(st.dataset.situacion);
    if (e.target.closest('[data-pedir-act]')) return pedirActualizacion();
    if (e.target.closest('[data-mas-acciones]')) return masAcciones();
    if (e.target.closest('#mas-ficha')) return masFicha();
    if (e.target.closest('#suprimir')) return eliminar();
    if (e.target.closest('#unir')) unir();
  });

  // Situación (A y K): se confirma lo que reportaron P o C, o se cambia; volver a «activa» no pregunta
  async function cambiarSituacion(estado) {
    if (estado !== 'activa' && p.situacion?.estado !== estado
      && !await confirmar(`¿Marcar a ${p.nombre} como «${SITUACIONES[estado]}»? Sale de las listas y las colas; no se borra nada.`, { si: 'Marcar' })) return;
    try { p = await api.post(`/api/personas/${id}/situacion`, { estado, confirmar: true }); aviso('Situación guardada'); pintar(); refrescarInsignias(); } catch (err) { avisoError(err); }
  }

  async function pedirActualizacion() {
    const { el: d, cerrar, listo } = dialogo({
      titulo: 'Pedir actualización',
      cuerpo: html`<label class="campo"><span>¿Qué hay que actualizar?</span><textarea name="nota" maxlength="1000" placeholder="Confirmar el celular y la dirección"></textarea></label>`,
      pie: html`<button class="btn" data-cerrar>Cancelar</button><button class="btn primario" data-ok>Pedir</button>`,
      sucio: hayEscrito,
    });
    d.querySelector('[data-ok]').addEventListener('click', () => cerrar($('[name="nota"]', d).value.trim()));
    const nota = await listo;
    if (nota === null || nota === undefined) return;
    try { p = await api.post(`/api/personas/${id}/actualizacion`, { pedir: true, nota: nota || null }); aviso('Actualización pedida'); pintar(); refrescarInsignias(); } catch (err) { avisoError(err); }
  }

  // Eliminar (A y K), con una sola pregunta y dos salidas: un registro errado o de prueba se borra y se puede volver a
  // registrar; la supresión a pedido del titular (Ley 1581) deja una huella cifrada para que no vuelva a entrar. Las
  // dos borran también las fichas unidas con ella y el detalle de su auditoría
  function eliminar() {
    const { el: d, cerrar } = dialogo({
      titulo: 'Eliminar habitante',
      cuerpo: html`<p style="margin-top:0">Se borran los datos de <b>${p.nombre}</b>. No se puede deshacer.</p>
        <div class="opciones-eliminar">
          <button type="button" class="btn peligro" data-eliminar="0">Eliminar (registro errado o de prueba)</button>
          <button type="button" class="btn peligro" data-eliminar="1">Suprimir por solicitud del titular (Ley 1581): no se podrá volver a registrar</button>
        </div>`,
      pie: html`<button class="btn" data-cerrar>Cancelar</button>`,
    });
    d.addEventListener('click', async (e) => {
      const b = e.target.closest('[data-eliminar]');
      if (!b) return;
      const bloquear = b.dataset.eliminar === '1';
      for (const x of $$('[data-eliminar]', d)) x.disabled = true;
      try {
        await api.del(bloquear ? `/api/personas/${id}` : `/api/personas/${id}?bloquear=0`);
        cerrar();
        aviso(bloquear ? 'Datos suprimidos' : 'Habitante eliminado');
        sucio = false;
        ir('/personas');
      } catch (err) { avisoError(err); for (const x of $$('[data-eliminar]', d)) x.disabled = false; }
    });
  }

  el.addEventListener('input', (e) => {
    if (!e.target.closest('#f-datos') || e.target.name?.startsWith('aut_') || e.target.matches('[data-buscar-lider]')) return;
    marcarSucio();
    // Cambiar un documento existente (A y K) ofrece escribir el motivo (opcional)
    if (e.target.name === 'cedula') {
      const nuevo = e.target.value.trim() !== String(p.cedula ?? '');
      const mot = $('[data-motivo-cedula]', el);
      if (mot) mot.hidden = !nuevo;
    }
  });
  enlazarVotacion(el, cat);
  enlazarAutorizacion(el);

  // Lo que cambió frente a lo que se pintó (`formInicial`), no frente a `p`: si el navegador vació un valor que no puede
  // mostrar (fecha imposible, número con letras, opción que ya no existe) y nadie lo tocó, no se borra
  function cambios() {
    const f = $('#f-datos', el);
    const ahora = leerForm();
    const tocado = (k) => ahora[k] !== formInicial[k];
    const cuerpo = {}, base = {};
    const extra = {};
    for (const [k, val] of Object.entries(ahora)) {
      if (k.startsWith('et:') || AUXILIARES.includes(k) || !tocado(k)) continue;
      if (k.startsWith('extra.')) { extra[k.slice(6)] = val === '' ? null : val; continue; }
      // «Borrar el dato» (-) va como null: el servidor lo borra
      if (k.startsWith('sens_')) { if (val) (cuerpo.sensibles ||= {})[k.slice(5)] = val === '-' ? null : val; continue; }
      let v = val;
      if (typeof v === 'string') v = v.trim() === '' ? null : v.trim();
      if (NUMEROS.includes(k) && v != null) v = Number(v);
      if (k === 'jefe_hogar') v = v == null ? null : v === 'si';
      cuerpo[k] = v;
      base[k] = p[k] ?? null;
    }
    if (Object.keys(extra).length) cuerpo.extra = extra;
    // Con fecha de nacimiento la edad del campo es la calculada: el servidor la saca de la fecha
    if (ahora.fecha_nacimiento?.trim()) { delete cuerpo.edad; delete base.edad; }
    // Puesto y mesa: si cambió cualquiera de sus campos, van los cuatro como los muestra el formulario
    if (['puesto', 'puesto_texto', 'municipio', 'mesa'].some(tocado)) {
      Object.assign(cuerpo, cuerpoVotacion(f.puesto.value, { texto: f.puesto_texto?.value.trim(), municipio: f.municipio?.value.trim(), mesa: f.mesa?.value }));
      if (!f.puesto.value) cuerpo.puesto_id = null;
      if (f.mesa && f.mesa.value === '' && formInicial.mesa !== '') cuerpo.mesa = null;
    }
    if (tocado('votacion_verificada')) cuerpo.votacion_verificada = !!ahora.votacion_verificada;
    // Quien no administra solo suma un tipo: nunca lo manda en false (el servidor respondería 403) ni con su `base`
    // (sumar no depende del valor de antes y el servidor no lo compara)
    if (!adm) {
      for (const k of Object.keys(TIPOS_PERSONA)) {
        if (!(k in cuerpo)) continue;
        if (cuerpo[k] !== true) delete cuerpo[k];
        delete base[k];
      }
    }
    // Cambiar o borrar una cédula existente (A y K): el motivo es opcional (sin él, la auditoría dice «Corrección del
    // administrador»). Antes solo iba al cambiarla y borrarla daba un error
    if ('cedula' in cuerpo && p.cedula) {
      const motivo = ahora.motivo_cambio_cedula?.trim();
      if (motivo) cuerpo.motivo_cambio_cedula = motivo;
    }
    const etAhora = $$('[data-et][aria-pressed="true"]', f).map((b) => Number(b.dataset.et));
    const etAntes = Object.entries(formInicial).filter(([k, val]) => k.startsWith('et:') && val === 'true').map(([k]) => Number(k.slice(3)));
    if (etAhora.length !== etAntes.length || etAhora.some((x) => !etAntes.includes(x))) {
      cuerpo.etiquetas = etAhora;
      cuerpo.etiquetas_base = etAntes;
    }
    if (Object.keys(base).length) cuerpo.base = base;
    return { cuerpo };
  }

  async function guardarCambios(cuerpo) {
    try {
      p = await api.patch(`/api/personas/${id}`, cuerpo);
      aviso('Ficha actualizada');
      for (const a of p.avisos || []) aviso(typeof a === 'string' ? a : a.mensaje || '', 'ok', 7000);
      pintar({ conservar: false });
      return true;
    } catch (err) {
      if (err instanceof ErrorApi && err.codigo === 'cambiada') {
        const base = await dialogoCambiada(err, cuerpo);
        if (base) return guardarCambios({ ...cuerpo, base });
        await recargar();
        aviso('Se conservaron los datos actuales');
        return false;
      }
      // A y K: la cédula de otra ficha abre esa ficha o une las dos; la anterior de otra ficha las une o, si es otra
      // persona, la toma; la de alguien que pidió la supresión se usa solo si lo confirman, y la confirmación registra
      // su nueva autorización («Sí autoriza»)
      if (adm && err instanceof ErrorApi && err.codigo === 'cedula_ocupada' && err.detalle?.id) return cedulaDeOtra(err.detalle, cuerpo);
      if (adm && err instanceof ErrorApi && err.codigo === 'cedula_anterior_de_otra' && err.detalle?.id && !cuerpo.tomar_anterior) return cedulaDeOtra(err.detalle, cuerpo, true);
      if (adm && err instanceof ErrorApi && err.codigo === 'suprimida' && !cuerpo.forzar_suprimida) {
        if (!await confirmar('Esta persona pidió borrar sus datos (Ley 1581). Úsela solo si volvió a autorizar: al guardar queda registrado su «Sí autoriza».', { si: 'Sí autoriza: guardar', peligro: true })) return false;
        return guardarCambios({ ...cuerpo, forzar_suprimida: true, consentimiento: 'si' });
      }
      if (err instanceof ErrorApi && err.codigo === 'cedula_ocupada' && err.detalle?.id) aviso(`${err.message} (ficha ${err.detalle.id}${err.detalle.nombre ? ', ' + err.detalle.nombre : ''})`, 'error', 8000);
      else if (err instanceof ErrorApi && err.codigo === 'no_contactable') aviso(mensajeNoContactable(err), 'error', 8000);
      else if (err instanceof ErrorApi && err.detalle?.id) aviso(`${err.message} (ficha ${err.detalle.id})`, 'error', 6000);
      else avisoError(err);
      return false;
    }
  }

  // La cédula escrita es la actual de otra ficha: «Abrir esa ficha» o, si esta no tiene cédula (dos cédulas distintas
  // no se unen), «Unir con esa ficha»: esta conserva sus datos y recibe la cédula y lo que le falte. Lo demás que se
  // estaba guardando se guarda después de unir. Si es una cédula anterior de la otra ficha (`anterior`), en lugar de
  // abrirla se puede tomar: «Es otra persona: tomarla» reenvía lo mismo con `tomar_anterior`
  async function cedulaDeOtra(o, cuerpo, anterior = false) {
    const unible = !p.cedula;
    const { el: d, cerrar, listo } = dialogo({
      titulo: 'Cédula de otra ficha',
      cuerpo: html`<p style="margin-top:0">Esa cédula ${anterior ? 'es una anterior' : 'ya es'} de <b>${o.nombre || 'otra persona'}</b>${o.lugar ? ` (${titulo(o.lugar)})` : ''}, ficha ${o.id}.</p>
        ${unible ? html`<p class="sec">Si es la misma persona, una las dos fichas.</p>` : ''}`,
      pie: html`<button class="btn" data-cerrar>Cancelar</button>${anterior ? '' : html`<button class="btn" data-abrir-otra>Abrir esa ficha</button>`}${unible ? html`<button class="btn oscuro" data-unir-otra>Unir con esa ficha</button>` : ''}${anterior ? html`<button class="btn" data-tomar-otra>Es otra persona: tomarla</button>` : ''}`,
    });
    d.addEventListener('click', (e) => {
      if (e.target.closest('[data-abrir-otra]')) cerrar('abrir');
      else if (e.target.closest('[data-unir-otra]')) cerrar('unir');
      else if (e.target.closest('[data-tomar-otra]')) cerrar('tomar');
    });
    const que = await listo;
    if (que === 'abrir') { ir(`/personas/${o.id}`); return false; }
    if (que === 'tomar') return guardarCambios({ ...cuerpo, tomar_anterior: true });
    if (que !== 'unir') return false;
    try {
      p = await api.post(`/api/personas/${id}/fusionar`, { con_id: Number(o.id) });
      aviso('Fichas unidas');
      refrescarInsignias();
    } catch (err) { avisoError(err); return false; }
    const resto = { ...cuerpo, base: { ...(cuerpo.base || {}) } };
    for (const k of ['cedula', 'motivo_cambio_cedula', 'forzar_suprimida', 'tomar_anterior']) { delete resto[k]; delete resto.base[k]; }
    if (!Object.keys(resto.base).length) delete resto.base;
    if (Object.keys(resto).some((k) => k !== 'base')) return guardarCambios(resto);
    pintar({ conservar: false });
    return true;
  }

  el.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (e.target.id === 'f-nota') {
      try {
        p = await api.post(`/api/personas/${id}/notas`, { texto: e.target.texto.value }, { clave: nuevaClave() });
        aviso('Nota guardada'); pintar();
      } catch (err) { avisoError(err); }
      return;
    }
    if (e.target.id !== 'f-datos') return;
    const boton = e.target.querySelector('[type="submit"]');
    const { cuerpo, error } = cambios();
    if (error) { aviso(error, 'error'); return; }
    if (!Object.keys(cuerpo).length) { aviso('No hay cambios para guardar'); return; }
    boton.disabled = true;
    try { await guardarCambios(cuerpo); } finally { boton.disabled = false; }
  });

  async function unir() {
    const { el: d, cerrar } = dialogo({
      titulo: 'Unir con otra ficha', ancho: true,
      cuerpo: html`<p class="sec" style="margin-top:0">Busque la otra ficha de esta misma persona. Esta ficha conserva sus datos y recibe lo que le falte, más los trámites, reuniones y notas de la otra.</p>
        <input class="entrada" id="buscar-unir" placeholder="Nombre, cédula o teléfono">
        <div class="resultados" id="res-unir"></div>`,
    });
    const pintarRes = (filas) => montar($('#res-unir', d), html`${(Array.isArray(filas) ? filas : filas?.filas || []).filter((x) => x.id !== id).map((x) => html`<div class="resultado"><div class="q"><b>${x.nombre}</b>
      <small>${textoCedula(x) || 'sin cédula'} · ${x.telefono || 'sin teléfono'} · ${titulo(x.lugar || '')}${x.parecido ? ` · parecido ${x.parecido} %` : ''}</small></div>
      <button class="btn chico oscuro" data-con="${x.id}">Unir</button></div>`)}`);
    try { pintarRes(await api.get(`/api/personas/${id}/parecidas`)); } catch (err) { avisoError(err); }
    $('#buscar-unir', d).addEventListener('input', async (ev) => { if (ev.target.value.length >= 2) { try { pintarRes(await api.get('/api/buscar', { q: ev.target.value })); } catch { /* sigue escribiendo */ } } });
    $('#res-unir', d).addEventListener('click', async (ev) => {
      const b = ev.target.closest('[data-con]');
      if (!b) return;
      // Un solo toque no une dos fichas: el botón queda abajo de la hoja, donde cae el pulgar
      const otra = b.closest('.resultado')?.querySelector('b')?.textContent || 'la otra ficha';
      if (!await confirmar(`¿Unir la ficha de ${otra} con la de ${p.nombre}? Esta conserva sus datos y recibe lo que le falte, más los trámites, reuniones y notas de la otra, que deja de aparecer por separado.`, { si: 'Unir las fichas' })) return;
      try {
        p = await api.post(`/api/personas/${id}/fusionar`, { con_id: Number(b.dataset.con) });
        cerrar(); aviso('Fichas unidas'); pintar(); refrescarInsignias();
      } catch (err) { avisoError(err); }
    });
  }

  pintar();
  return () => { turnoMini++; quitarPendiente(); obsBarra?.disconnect(); mini?.remove(); mini = null; };
}

function resumenDetalle(txt) {
  try {
    const d = JSON.parse(txt);
    return Object.entries(d).map(([k, v]) => `${k}: ${v && typeof v === 'object' && 'antes' in v ? `${v.antes ?? '—'} → ${v.despues ?? '—'}` : JSON.stringify(v)}`).join('\n');
  } catch { return txt; }
}
