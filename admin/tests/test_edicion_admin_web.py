"""La edición sin restricciones de A y K en la ficha, en el computador y en el celular (con las listas como chips):

* ✕ junto a una cédula anterior la quita (POST con la cédula en el cuerpo, no en la dirección).
* Cambiar o borrar la cédula no pide motivo; la de alguien que pidió la supresión se usa tras una sola confirmación
  (se reintenta con `forzar_suprimida` y registra su «Sí autoriza»); la de otra ficha ofrece «Abrir esa ficha» y «Unir
  con esa ficha».
* «Ver valores» muestra los datos sensibles; «Borrar el dato» los borra (null); un campo propio inactivo con valor se
  ve y se vacía. Con los sensibles activos, toda categoría se elige sin una autorización por categoría (A, K y P): la
  autorización ya no tiene casillas sensibles y la de la ficha no trae nada marcado.
* «Corregir número» en el menú del teléfono (los dos números en el cuerpo); la situación y «Pedir actualización» desde la tarjeta «Seguimiento».
* «Eliminar» abre un solo diálogo con dos salidas; «Eliminar (registro errado o de prueba)» manda `?bloquear=0` y
  vuelve a Habitantes.
* El planillero no ve nada de eso.

Sin MongoDB: el navegador abre la ficha del panel y la API se responde aquí. Solo personas inventadas."""
import json
import subprocess

import pytest

from app import acceso, modelo, proyeccion
from test_agente_mapa import requiere_navegador
from test_formularios_datos import panel_sin_base  # noqa: F401 (fixture)

GUION = r"""// Uso: node <guion> <url del panel> <rol> <permisos en JSON> <editables en JSON> <movil: 0|1> [menor: 0|1]
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const [base, rol, permisos, editables, movil, menor] = process.argv.slice(2);
const adm = rol !== 'planillero';
(async () => {
  const b = await chromium.launch();
  const page = await b.newPage(movil === '1'
    ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }
    : { viewport: { width: 1280, height: 900 } });
  const errores = [], pedidos = [];
  page.on('pageerror', (e) => errores.push(e.message));
  const json = (cuerpo, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(cuerpo) });
  let ficha = { id: 9, nombre: 'ROSALBA INVENTADA EDITA', lugar_id: 1, lugar_nombre: 'EL PRADO', zona: 'urbana',
    cedula: '90000999', tipo_documento: 'CC', cedulas_anteriores: ['90000123'], consentimiento: 'si', faltan: [],
    votacion: null, no_disponible: {}, etiquetas: [], acercamientos: [], reuniones: [], situacion: null,
    requiere_actualizacion: null, telefono: '3001112233',
    telefonos: [{ numero: '3001112233', tipo: 'celular', estado: 'sin_verificar', fuentes: ['panel'] }],
    sensibles_autorizados: [], sensibles_registrados: ['etnia'], extra: { vereda_vieja: 'La Inventada' },
    editables: JSON.parse(editables), ...(menor === '1' ? { menor: true } : {}) };
  const catalogo = { lugares: [{ id: 1, nombre: 'EL PRADO', tipo: 'barrio', zona: 'urbana' }], puestos: [], etiquetas: [],
    campos: [{ id: 1, clave: 'vereda_vieja', etiqueta: 'Vereda antigua', tipo: 'texto', activo: false }],
    sensibles_activos: true };
  // La API de la ficha: se anota cada escritura y se responde como el servidor
  await page.route(/\/api\/(personas\/9|catalogos|insignias)(\/|\?|$)/, (r) => {
    const q = r.request(), u = new URL(q.url()), m = q.method();
    const ruta = u.pathname + u.search;
    const c = m === 'GET' || m === 'DELETE' ? null : q.postDataJSON();
    if (m !== 'GET') pedidos.push({ m, ruta, c });
    if (ruta.startsWith('/api/catalogos')) return r.fulfill(json(catalogo));
    if (ruta === '/api/insignias') return r.fulfill(json({}));
    if (ruta === '/api/personas/9/sensibles') return r.fulfill(json({ sensibles: { etnia: 'Raizal' }, autorizados: [] }));
    if (m === 'DELETE') return r.fulfill(json({ ok: true }));
    if (m === 'PATCH') {
      if (c.cedula === '90000555' && !c.forzar_suprimida) return r.fulfill(json({ detail: { mensaje: 'Esta persona pidió borrar sus datos', codigo: 'suprimida' } }, 409));
      if (c.cedula === '90000777') return r.fulfill(json({ detail: { mensaje: 'La cédula ya pertenece a OTRA PERSONA INVENTADA', codigo: 'cedula_ocupada', id: 12, nombre: 'OTRA PERSONA INVENTADA', lugar: 'EL PRADO' } }, 409));
      const { base: _b, forzar_suprimida: _f, motivo_cambio_cedula: _m, sensibles: _s, extra, ...resto } = c;
      ficha = { ...ficha, ...resto, ...(extra ? { extra: { ...ficha.extra, ...extra } } : {}) };
    } else if (ruta.endsWith('/cedulas-anteriores/quitar')) ficha = { ...ficha, cedulas_anteriores: [] };
    else if (ruta.endsWith('/corregir')) ficha = { ...ficha, telefono: c.numero, telefonos: [{ ...ficha.telefonos[0], numero: c.numero }, { ...ficha.telefonos[0], estado: 'retirado' }] };
    else if (ruta.endsWith('/situacion')) ficha = { ...ficha, situacion: { estado: c.estado, confirmada: true } };
    else if (ruta.endsWith('/actualizacion')) ficha = { ...ficha, requiere_actualizacion: { motivo: 'administrador', nota: c.nota } };
    else if (ruta.endsWith('/fusionar')) ficha = { ...ficha, cedula: '90000777' };
    return r.fulfill(json(ficha));
  });
  await page.goto(base + '/', { waitUntil: 'networkidle' });
  const src = await page.evaluate(() => document.querySelector('script[type=module]').src);
  await page.evaluate(async ([rol, permisos, src]) => {
    const a = await import(new URL('api.js', src).href);
    a.configurar({ token: 'csrf-de-prueba', usuario: 'usuario5', uid: 5, rol, permisos: JSON.parse(permisos), excepto: [] });
    const m = await import(new URL('vistas/ficha.js', src).href);
    const el = document.createElement('div');
    el.id = 'prueba-ficha';
    document.body.append(el);
    window.idas = [];
    await m.vistaFicha(el, { params: ['9'], ir(r) { window.idas.push(r); } });
  }, [rol, permisos, src]);
  const F = '#prueba-ficha';
  const f = `${F} #f-datos`;
  await page.waitForSelector(f);
  const v = { chips: await page.evaluate(() => document.documentElement.classList.contains('modo-chips')) };
  const hay = (sel) => page.$$eval(sel, (xs) => xs.length);
  const abrir = async (bloque) => {
    const d = `${f} details[data-bloque="${bloque}"]`;
    if (!await page.$eval(d, (x) => x.open)) await page.click(`${d} > summary`);
  };
  // Elegir en una lista como lo haría la persona: la lista en el computador, el chip en el celular
  const elegir = async (nombre, valor) => {
    const sel = `${f} select[name="${nombre}"]`;
    if (await page.$eval(sel, (x) => x.classList.contains('con-chips'))) await page.click(`${sel} ~ .opciones-lista button[data-opcion="${valor}"]`);
    else await page.selectOption(sel, valor);
  };
  const si = () => page.click('dialog[open] [data-si]');
  const hasta = async (n) => { for (let i = 0; i < 100 && pedidos.length < n; i++) await page.waitForTimeout(50); };
  const cuando = (fn) => page.waitForFunction(fn, null, { timeout: 5000 });
  const tranquila = () => page.waitForFunction(() => !document.querySelector('dialog[open]')
    && document.querySelector('#prueba-ficha #estado-form')?.textContent.trim() === '', null, { timeout: 5000 });
  // Lo que se ve
  v.ve = {
    quitar_cedula: await hay(`${f} [data-quitar-cedula="90000123"]`),
    inactivo: await page.$$eval(`${f} label.campo > span`, (xs) => xs.some((x) => x.textContent.includes('Vereda antigua (inactivo)'))),
    borrar_sensible: await hay(`${f} select[name="sens_etnia"] option[value="-"]`),
    ver_valores: await hay(`${f} [data-ver-sensibles]`),
    aut_sensible: await hay(`${f} [name="aut_sensible"]`),
    aut_marcada: await hay(`${f} [name="aut_estado"]:checked`),
    situacion: await hay(`${F} [data-situacion]`),
    pedir: await hay(`${F} [data-pedir-act]`),
    eliminar: await hay(`${F} #suprimir`),
  };
  // Las listas sensibles: [nombre, deshabilitada, opciones] (ninguna categoría autorizada en la ficha)
  v.sens = await page.$$eval(`${f} select[name^="sens_"]`, (xs) => xs.map((x) => [x.name, x.disabled, [...x.options].map((o) => o.value)]));
  if (menor === '1') {
    // Un menor de edad: solo se mira el bloque sensible
    v.nota_sensibles = await page.$eval(`${f} details[data-bloque="sensibles"] > p.sec`, (x) => x.textContent);
    v.errores = errores;
    console.log(JSON.stringify(v));
    await b.close();
    return;
  }
  await page.click(`${F} [data-menu-tel="3001112233"]`);
  v.menu_tel = await page.$$eval('dialog[open] [data-accion-tel]', (xs) => xs.map((x) => x.dataset.accionTel));
  await page.click('dialog[open] [data-cerrar]');
  if (!adm) {
    // P elige el valor de una categoría que nadie autorizó por separado y guarda
    await abrir('sensibles');
    await elegir('sens_victima', 'Sí');
    await page.$eval(f, (x) => x.requestSubmit());
    await hasta(1);
    await tranquila();
    v.pedidos = pedidos;
    v.errores = errores;
    console.log(JSON.stringify(v));
    await b.close();
    return;
  }
  // ✕ de la cédula anterior, con una confirmación
  await page.click(`${f} [data-quitar-cedula="90000123"]`);
  await si();
  await hasta(1);
  await cuando(() => !document.querySelector('#prueba-ficha [data-quitar-cedula]'));
  v.quitada = await hay(`${f} [data-quitar-cedula]`);
  // «Ver valores»
  await abrir('sensibles');
  await page.click(`${f} [data-ver-sensibles]`);
  await page.waitForSelector(`${f} #valores-sensibles b`);
  v.valores = await page.$eval(`${f} #valores-sensibles`, (x) => x.textContent);
  // «Borrar el dato», un valor nuevo sin autorización por categoría y vaciar el campo inactivo, en un solo guardado
  await elegir('sens_etnia', '-');
  await elegir('sens_victima', 'Sí');
  await abrir('necesidades');
  await page.fill(`${f} [name="extra.vereda_vieja"]`, '');
  await page.$eval(f, (x) => x.requestSubmit());
  await hasta(2);
  await tranquila();
  // La cédula de quien pidió la supresión: una confirmación y se reintenta con forzar_suprimida; sin motivo
  await page.fill(`${f} [name=cedula]`, '90000555');
  v.motivo_visible = await page.$eval(`${f} [data-motivo-cedula]`, (x) => !x.hidden);
  await page.$eval(f, (x) => x.requestSubmit());
  await page.waitForSelector('dialog[open] [data-si]');
  v.confirmacion = await page.$eval('dialog[open] .cuerpo', (x) => x.textContent.trim());
  await si();
  await hasta(4);
  await tranquila();
  // Borrar la cédula: sin motivo y sin error
  await page.fill(`${f} [name=cedula]`, '');
  await page.$eval(f, (x) => x.requestSubmit());
  await hasta(5);
  await tranquila();
  v.cedula_borrada = await page.$eval(`${f} [name=cedula]`, (x) => x.value);
  // La cédula de otra ficha: «Abrir esa ficha» o «Unir con esa ficha» (esta quedó sin cédula)
  await page.fill(`${f} [name=cedula]`, '90000777');
  await page.$eval(f, (x) => x.requestSubmit());
  await page.waitForSelector('dialog[open] [data-unir-otra]');
  v.otra = await page.$$eval('dialog[open] .pie .btn', (xs) => xs.map((x) => x.textContent.trim()));
  await page.click('dialog[open] [data-unir-otra]');
  await hasta(7);
  await tranquila();
  v.cedula_unida = await page.$eval(`${f} [name=cedula]`, (x) => x.value);
  // «Corregir número»
  await page.click(`${F} [data-menu-tel="3001112233"]`);
  await page.click('dialog[open] [data-accion-tel="corregir"]');
  await page.fill('dialog[open] #f-corregir [name=numero]', '300 111 2244');
  await page.click('dialog[open] #g-corregir');
  await hasta(8);
  await tranquila();
  // Situación y «Pedir actualización»
  await page.click(`${F} [data-situacion="no_reside"]`);
  await si();
  await hasta(9);
  await cuando(() => !document.querySelector('#prueba-ficha [data-situacion="no_reside"]'));
  v.situacion = await page.$eval(`${F} .seguimiento-ficha`, (x) => x.textContent.replace(/\s+/g, ' ').trim());
  await page.click(`${F} [data-pedir-act]`);
  await page.fill('dialog[open] [name=nota]', 'Confirmar la dirección');
  await page.click('dialog[open] [data-ok]');
  await hasta(10);
  await cuando(() => !document.querySelector('#prueba-ficha [data-pedir-act]'));
  v.pedir_tras = await hay(`${F} [data-pedir-act]`);
  // La autorización: «Sí» sin casillas sensibles; al pintarse de nuevo la ficha, nada queda marcado
  await abrir('autorizacion');
  await page.click(`${f} label:has(> [name="aut_estado"][value="si"])`);
  v.aut_sensible_tras_si = await hay(`${f} [name="aut_sensible"]`);
  await page.click(`${f} [data-registrar-autorizacion]`);
  await hasta(11);
  await cuando(() => !document.querySelector('#prueba-ficha [name="aut_estado"]:checked'));
  // «Eliminar»: en el celular está en el menú ⋯ de la cabecera
  if (movil === '1') { await page.click(`${F} #mas-ficha`); await page.click('dialog[open] [data-ficha="suprimir"]'); }
  else await page.click(`${F} #suprimir`);
  await page.waitForSelector('dialog[open] [data-eliminar]');
  v.salidas = await page.$$eval('dialog[open] [data-eliminar]', (xs) => xs.map((x) => [x.dataset.eliminar, x.textContent.trim()]));
  v.salidas_altas = await page.$$eval('dialog[open] [data-eliminar]', (xs) => xs.map((x) => x.getBoundingClientRect().height));
  await page.click('dialog[open] [data-eliminar="0"]');
  await hasta(12);
  await page.waitForFunction(() => window.idas.length > 0, null, { timeout: 5000 });
  v.idas = await page.evaluate(() => window.idas);
  v.pedidos = pedidos;
  v.errores = errores;
  console.log(JSON.stringify(v));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""

CASOS = [
    ("planillero", sorted(acceso.PERMISOS["planillero"]), list(proyeccion.EDITABLES_P)),
    ("coordinador", ["*"], list(proyeccion.EDITABLES_A)),
    ("admin", ["*"], list(proyeccion.EDITABLES_A)),
]


def _correr(panel, tmp_path, rol, permisos, editables, movil, menor="0") -> dict:
    guion = tmp_path / "edicion_admin.cjs"
    guion.write_text(GUION, encoding="utf-8")
    r = subprocess.run(["node", str(guion), panel, rol, json.dumps(permisos), json.dumps(editables), movil, menor],
                       capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, (r.stdout[-3000:], r.stderr[-3000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


@requiere_navegador
@pytest.mark.parametrize("movil", ["0", "1"], ids=["computador", "celular"])
@pytest.mark.parametrize("rol,permisos,editables", CASOS, ids=[c[0] for c in CASOS])
def test_edicion_sin_restricciones_de_a_y_k(panel_sin_base, tmp_path, rol, permisos, editables, movil):
    v = _correr(panel_sin_base, tmp_path, rol, permisos, editables, movil)
    assert v["errores"] == []
    assert v["chips"] is (movil == "1")
    # Con los sensibles activos y ninguna categoría autorizada, toda lista sensible se puede elegir (antes, «Sin
    # autorización» y deshabilitada); «Borrar el dato» sigue siendo de A y K
    valores = {k: ["", *s["valores"]] for k, s in modelo.SENSIBLES.items()}
    borrar = ["-"] if rol != "planillero" else []
    assert v["sens"] == [["sens_etnia", False, valores["etnia"] + borrar],
                         ["sens_discapacidad", False, valores["discapacidad"]],
                         ["sens_victima", False, valores["victima"]]]
    if rol == "planillero":
        # P: nada de lo nuevo, y su menú del teléfono sigue igual; la ficha no trae nada marcado en la autorización
        assert v["ve"] == {"quitar_cedula": 0, "inactivo": False, "borrar_sensible": 0, "ver_valores": 0,
                           "aut_sensible": 0, "aut_marcada": 0, "situacion": 0, "pedir": 0, "eliminar": 0}
        assert "corregir" not in v["menu_tel"] and "retirar" not in v["menu_tel"]
        # Elige el valor de una categoría sin autorización por categoría: un solo PATCH, solo con ese dato
        assert [(x["m"], x["ruta"], x["c"]) for x in v["pedidos"]] == [
            ("PATCH", "/api/personas/9", {"sensibles": {"victima": "Sí"}})]
        return
    # Sin casillas sensibles en la autorización; la de la ficha no trae nada marcado
    assert v["ve"] == {"quitar_cedula": 1, "inactivo": True, "borrar_sensible": 1, "ver_valores": 1,
                       "aut_sensible": 0, "aut_marcada": 0, "situacion": 2, "pedir": 1, "eliminar": 1}
    assert v["aut_sensible_tras_si"] == 0
    assert "corregir" in v["menu_tel"]
    p = [(x["m"], x["ruta"], x["c"]) for x in v["pedidos"]]
    # La cédula anterior va en el cuerpo, no en la dirección
    assert p[0] == ("POST", "/api/personas/9/cedulas-anteriores/quitar", {"cedula": "90000123"})
    assert v["quitada"] == 0
    assert "Raizal" in v["valores"]
    # «Borrar el dato» va como null, igual que el campo propio inactivo vaciado; el valor nuevo, sin más pasos
    assert p[1][:2] == ("PATCH", "/api/personas/9")
    assert p[1][2]["sensibles"] == {"etnia": None, "victima": "Sí"} and p[1][2]["extra"] == {"vereda_vieja": None}
    # Cambiar la cédula: el motivo es opcional y no se manda vacío; la suprimida se confirma y se fuerza
    assert v["motivo_visible"] is True
    assert "pidió borrar sus datos" in v["confirmacion"]
    assert p[2][2] == {"cedula": "90000555", "base": {"cedula": "90000999"}}
    assert p[3][2] == {"cedula": "90000555", "base": {"cedula": "90000999"}, "forzar_suprimida": True,
                       "consentimiento": "si"}
    # Borrarla: null y sin motivo
    assert p[4][2] == {"cedula": None, "base": {"cedula": "90000555"}}
    assert v["cedula_borrada"] == ""
    # La de otra ficha: abrirla o unir; al unir no se vuelve a mandar la cédula
    assert v["otra"] == ["Cancelar", "Abrir esa ficha", "Unir con esa ficha"]
    assert p[5][2] == {"cedula": "90000777", "base": {"cedula": None}}
    assert p[6] == ("POST", "/api/personas/9/fusionar", {"con_id": 12})
    assert v["cedula_unida"] == "90000777"
    # Los dos números van en el cuerpo, no en la dirección
    assert p[7] == ("POST", "/api/personas/9/telefonos/corregir", {"anterior": "3001112233", "numero": "300 111 2244"})
    assert p[8] == ("POST", "/api/personas/9/situacion", {"estado": "no_reside", "confirmar": True})
    assert "Ya no vive en Yondó" in v["situacion"]
    assert p[9] == ("POST", "/api/personas/9/actualizacion", {"pedir": True, "nota": "Confirmar la dirección"})
    assert v["pedir_tras"] == 0
    assert p[10][:2] == ("POST", "/api/personas/9/autorizacion")
    assert p[10][2]["estado"] == "si" and "sensibles" not in p[10][2]
    # «Eliminar»: dos salidas en un diálogo; la de un registro errado no bloquea un nuevo registro
    assert [k for k, _ in v["salidas"]] == ["0", "1"]
    assert v["salidas"][0][1] == "Eliminar (registro errado o de prueba)"
    assert "Ley 1581" in v["salidas"][1][1]
    assert all(h >= 44 for h in v["salidas_altas"])
    assert p[11] == ("DELETE", "/api/personas/9?bloquear=0", None)
    assert v["idas"] == ["/personas"]
    assert len(p) == 12


@requiere_navegador
@pytest.mark.parametrize("rol,permisos,editables", CASOS, ids=[c[0] for c in CASOS])
def test_a_un_menor_no_se_le_eligen_datos_sensibles(panel_sin_base, tmp_path, rol, permisos, editables):
    """La ficha de un menor de edad no ofrece valores sensibles a nadie (Ley 1581, art. 7); A y K siguen pudiendo
    borrar el que ya estaba guardado, y la ficha se lo dice."""
    v = _correr(panel_sin_base, tmp_path, rol, permisos, editables, "0", menor="1")
    assert v["errores"] == []
    borrar = ["-"] if rol != "planillero" else []
    assert v["sens"] == [["sens_etnia", rol == "planillero", ["", *borrar]],
                         ["sens_discapacidad", True, [""]],
                         ["sens_victima", True, [""]]]
    assert "menor de edad" in v["nota_sensibles"]
    # A y K, que pueden borrar el dato guardado, leen qué hacer con él
    assert ("borre los que tiene guardados" in v["nota_sensibles"]) is (rol != "planillero")
