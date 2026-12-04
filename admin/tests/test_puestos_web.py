"""Puestos de votación en Ajustes y en la ficha, en Chromium contra el panel de verdad (uvicorn, en /panel como en
Railway).

* La tabla de puestos dice cuántos habitantes tiene cada uno (con enlace a Habitantes filtrado por ese puesto).
* «Borrar» un puesto con habitantes abre un solo diálogo: «Pasarlos a otro puesto» (los otros puestos de la elección)
  o «Dejarlos sin puesto (por confirmar)»; el botón lo confirma y manda DELETE con `reasignar_a`. Un puesto sin
  habitantes solo pregunta y manda DELETE sin más; si alguien lo tomó con el diálogo abierto, el 409 lo vuelve a abrir
  con las dos opciones.
* «Editar» deja cambiar el código; bajar las mesas avisa cuántos habitantes quedaron con una mesa mayor.
* La ficha de alguien con un puesto que no está en el catálogo (de otra elección) lo muestra elegido con «(fuera del
  catálogo)»; un puesto inactivo dice «(inactivo)» al administrador. Guardar solo la mesa (mayor que las del puesto)
  la manda con `mesa_libre` y la votación sigue en su elección, «por confirmar».
* En el celular: sin desborde, el diálogo de borrar con objetivos de 44 px y la lista a 16 px.

Sin errores de consola ni violaciones de la CSP. Solo puestos y personas inventados. Se salta si no hay Node con
Playwright, salvo en el CI."""
import json
import subprocess

import pytest

from app import db as bd
from app import modelo
from conftest import insertar_personas
from test_agente_navegador import _servir, requiere_navegador

GUION = r"""const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const [base, usuario, clave, datosJson] = process.argv.slice(2);
const datos = JSON.parse(datosJson);
const espera = { timeout: 25000 };
const salida = { errores: [], csp: [], borrados: [], parches: [] };

(async () => {
  const nav = await chromium.launch();
  async function entrar(op) {
    const ctx = await nav.newContext(op);
    await ctx.addInitScript(() => {
      window.limpio = (s) => (s || '').replace(/\s+/g, ' ').trim();
      window.__csp = [];
      document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));
    });
    await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, (r) => r.abort());
    const page = await ctx.newPage();
    page.on('pageerror', (e) => salida.errores.push(String(e)));
    page.on('console', (m) => { if (m.type() === 'error' && !/401|403|409|Failed to load resource|fonts\.g/.test(m.text())) salida.errores.push(m.text()); });
    page.on('request', (r) => {
      if (r.method() === 'DELETE' && r.url().includes('/api/puestos/')) salida.borrados.push(r.url().split('/api/')[1]);
      if (r.method() === 'PATCH' && r.url().includes('/api/puestos/')) salida.parches.push(JSON.parse(r.postData()));
      if (r.method() === 'PATCH' && r.url().includes(`/api/personas/${datos.fuera}`)) salida.ficha_cuerpo = JSON.parse(r.postData());
    });
    await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
    await page.fill('#f-login [name=usuario]', usuario);
    await page.fill('#f-login [name=clave]', clave);
    await page.click('#f-login button[type=submit]');
    await page.waitForSelector('#app #vista > .vista', espera);
    return { ctx, page };
  }
  const abrirAjustes = async (page) => {
    await page.goto(base + '/ajustes', { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#tabla-puestos', espera);
  };
  const fila = (page, id) => page.evaluate((id) => {
    const tr = document.querySelector(`[data-fila-puesto="${id}"]`);
    if (!tr) return null;
    const a = tr.querySelector('[data-habitantes] a');
    return { habitantes: window.limpio(tr.querySelector('[data-habitantes]').textContent), enlace: a?.getAttribute('href') || null,
      borrar: !!tr.querySelector('[data-borrar-puesto]') };
  }, id);

  const { ctx, page } = await entrar({ viewport: { width: 1360, height: 900 } });
  await abrirAjustes(page);
  salida.cabeza = await page.$$eval('#tabla-puestos thead th', (ths) => ths.map((t) => t.textContent.trim()));
  salida.antes = { origen: await fila(page, datos.origen), destino: await fila(page, datos.destino), vacio: await fila(page, datos.vacio) };

  // ── Borrar con habitantes: pasarlos a otro puesto ──
  await page.click(`[data-borrar-puesto="${datos.origen}"]`);
  await page.waitForSelector('#f-borrar-puesto', espera);
  salida.dialogo = await page.evaluate(() => {
    const d = document.querySelector('#f-borrar-puesto').closest('dialog');
    return { titulo: d.querySelector('h2').textContent.trim(), texto: window.limpio(d.querySelector('#f-borrar-puesto p').textContent),
      radios: [...d.querySelectorAll('input[name=destino]')].map((r) => [r.value, r.checked, window.limpio(r.closest('label').textContent)]),
      opciones: [...d.querySelectorAll('select[name=reasignar_a] option')].map((o) => window.limpio(o.textContent)),
      boton: d.querySelector('#borrar-puesto-si').textContent.trim() };
  });
  // «Dejarlos sin puesto» esconde la lista; volver a «Pasarlos» la muestra
  await page.check('#f-borrar-puesto input[value=soltar]');
  salida.listaOculta = await page.$eval('#f-borrar-puesto [data-otro]', (x) => x.hidden);
  await page.check('#f-borrar-puesto input[value=otro]');
  await page.selectOption('#f-borrar-puesto [name=reasignar_a]', String(datos.destino));
  await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/api/puestos/${datos.origen}`) && r.request().method() === 'DELETE', espera),
    page.click('#borrar-puesto-si'),
  ]);
  await page.waitForFunction((id) => !document.querySelector(`[data-fila-puesto="${id}"]`) && !document.querySelector('dialog[open]'), datos.origen, espera);
  salida.avisoBorrar = await page.evaluate(() => window.limpio(document.querySelector('#avisos')?.textContent));
  salida.despues = { origen: await fila(page, datos.origen), destino: await fila(page, datos.destino) };

  // ── Borrar sin habitantes: solo pregunta ──
  await page.click(`[data-borrar-puesto="${datos.vacio}"]`);
  await page.waitForSelector('#borrar-puesto-si', espera);
  salida.dialogoVacio = await page.evaluate(() => ({ form: !!document.querySelector('#f-borrar-puesto'),
    texto: window.limpio(document.querySelector('#borrar-puesto-si').closest('dialog').querySelector('.cuerpo').textContent) }));
  await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/api/puestos/${datos.vacio}`) && r.request().method() === 'DELETE', espera),
    page.click('#borrar-puesto-si'),
  ]);
  await page.waitForFunction((id) => !document.querySelector(`[data-fila-puesto="${id}"]`), datos.vacio, espera);

  // ── Uno sin habitantes que alguien toma con el diálogo abierto: el 409 vuelve a abrirlo con las dos opciones ──
  await page.click(`[data-borrar-puesto="${datos.tomado}"]`);
  await page.waitForSelector('#borrar-puesto-si', espera);
  salida.toma = await page.evaluate(async ([base, pid, puesto]) => {
    const yo = await (await fetch(base + '/api/yo', { credentials: 'same-origin' })).json();
    const r = await fetch(base + `/api/personas/${pid}`, { method: 'PATCH', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': yo.csrf }, body: JSON.stringify({ puesto_id: puesto }) });
    return r.status;
  }, [base, datos.tardio, datos.tomado]);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/api/puestos/${datos.tomado}`) && r.request().method() === 'DELETE', espera),
    page.click('#borrar-puesto-si'),
  ]);
  await page.waitForSelector('#f-borrar-puesto', espera);
  salida.dialogoTomado = await page.evaluate(() => {
    const d = document.querySelector('#f-borrar-puesto').closest('dialog');
    return { abiertos: document.querySelectorAll('dialog[open]').length, texto: window.limpio(d.querySelector('#f-borrar-puesto p').textContent),
      radios: [...d.querySelectorAll('input[name=destino]')].map((r) => r.value) };
  });
  await page.check('#f-borrar-puesto input[value=soltar]');
  await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/api/puestos/${datos.tomado}`) && r.request().method() === 'DELETE', espera),
    page.click('#borrar-puesto-si'),
  ]);
  await page.waitForFunction((id) => !document.querySelector(`[data-fila-puesto="${id}"]`) && !document.querySelector('dialog[open]'), datos.tomado, espera);
  salida.avisoTomado = await page.evaluate(() => window.limpio(document.querySelector('#avisos')?.textContent));

  // ── Editar: código y menos mesas, con el aviso de cuántos quedaron por encima ──
  await page.click(`[data-puesto="${datos.destino}"]`);
  await page.waitForSelector('#f-puesto', espera);
  salida.codigoEditable = await page.$eval('#f-puesto [name=codigo]', (x) => ({ valor: x.value, deshabilitado: x.disabled }));
  await page.fill('#f-puesto [name=codigo]', '77-21');
  await page.fill('#f-puesto [name=mesas]', '3');
  await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/api/puestos/${datos.destino}`) && r.request().method() === 'PATCH', espera),
    page.click('dialog[open] #g'),
  ]);
  await page.waitForFunction(() => !document.querySelector('dialog[open]') && /mesa mayor/.test(document.querySelector('#avisos')?.textContent || ''), null, espera);
  salida.avisoMesas = await page.evaluate(() => window.limpio(document.querySelector('#avisos').textContent));

  // ── La ficha con un puesto fuera del catálogo ──
  await page.goto(base + `/personas/${datos.fuera}`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#f-datos select[name=puesto]', espera);
  salida.ficha = await page.evaluate(() => {
    const s = document.querySelector('#f-datos select[name=puesto]');
    return { valor: s.value, elegido: window.limpio(s.selectedOptions[0]?.textContent),
      inactivos: [...s.options].filter((o) => /\(inactivo\)/.test(o.textContent)).map((o) => o.value) };
  });
  // Cambiar solo la mesa (mayor que las del puesto) y guardar
  const vot = '#f-datos details[data-bloque=votacion]';
  if (!await page.$eval(vot, (x) => x.open)) await page.click(`${vot} > summary`);
  await page.fill('#f-datos [name=mesa]', '12');
  const [guardada] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/api/personas/${datos.fuera}`) && r.request().method() === 'PATCH', espera),
    page.click('#f-datos button[type=submit]'),
  ]);
  salida.fichaEstado = guardada.status();
  salida.csp.push(...await page.evaluate(() => window.__csp));
  await ctx.close();

  // ── En el celular ──
  const m = await entrar({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  await abrirAjustes(m.page);
  salida.movil = { desborde: await m.page.evaluate(() => document.documentElement.scrollWidth - innerWidth) };
  await m.page.click(`[data-borrar-puesto="${datos.destino}"]`);
  await m.page.waitForSelector('#f-borrar-puesto', espera);
  Object.assign(salida.movil, await m.page.evaluate(() => {
    const d = document.querySelector('#f-borrar-puesto').closest('dialog');
    // Lo que se toca y está a la vista: los botones, las dos opciones y la lista de puestos (en pantalla táctil, sus
    // chips: campos.js cambia una lista corta por chips y deja la lista escondida)
    const visibles = [...d.querySelectorAll('.pie .btn, label.casilla, select, button.opcion-lista')].filter((x) => x.getClientRects().length);
    return { altos: visibles.map((x) => Math.round(x.getBoundingClientRect().height)),
      chips: d.querySelectorAll('button.opcion-lista').length, letra: getComputedStyle(d.querySelector('select[name=reasignar_a]')).fontSize,
      desbordeDialogo: d.scrollWidth - d.clientWidth };
  }));
  await m.page.click('dialog[open] .pie [data-cerrar]');
  salida.movil.cerrado = await m.page.evaluate(() => !document.querySelector('dialog[open]'));
  salida.csp.push(...await m.page.evaluate(() => window.__csp));
  await m.ctx.close();
  console.log(JSON.stringify(salida));
  await nav.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.fixture
def panel(cfg, tmp_path):
    with _servir(cfg, tmp_path) as servido:
        yield servido


def _puesto(db, codigo: str, nombre: str, mesas: int, **extra) -> int:
    pid = bd.siguiente_id(db, "puestos")
    db.puestos.insert_one({"_id": pid, "eleccion": "2026-presidencial", "codigo": codigo, "zona": codigo[:2],
                           "nombre": nombre, "alias": [], "alias_ambiguos": [], "area": "cabecera", "mesas": mesas,
                           "habilitados": {"mujeres": 0, "hombres": 0, "total": 0}, "activo": True, **extra})
    return pid


def _vota(db, pid: int, puesto: dict, mesa: int) -> None:
    v = {"puesto_id": puesto["_id"], "puesto_nombre": puesto["nombre"], "puesto_texto": None, "mesa": mesa,
         "mesa_texto": None, "donde": "yondo", "municipio": None, "eleccion": puesto["eleccion"],
         "estado": "sin_verificar", "fuente": "panel"}
    db.personas.update_one({"_id": pid}, {"$set": {"votacion": v, **modelo.derivar_votacion(v)}})


@requiere_navegador
def test_puestos_en_ajustes_y_en_la_ficha(panel, cfg, tmp_path):
    base, app, _, _ = panel
    db = app.state.db
    origen = _puesto(db, "77-01", "COLEGIO INVENTADO EL ORIGEN", 20)
    destino = _puesto(db, "77-02", "ESCUELA INVENTADA EL DESTINO", 10)
    vacio = _puesto(db, "77-03", "CASETA INVENTADA SIN NADIE", 2)
    inactivo = _puesto(db, "77-04", "SALON INVENTADO CERRADO", 2, activo=False)
    viejo = _puesto(db, "77-05", "PUESTO INVENTADO DE OTRA ELECCION", 8, eleccion="2022-congreso")
    tomado = _puesto(db, "77-06", "SALA INVENTADA TOMADA", 3)
    a, b, c, tardio = insertar_personas(db, [{"nombre": "ANA INVENTADA MESA CINCO", "consentimiento": "pendiente"},
                                             {"nombre": "BETO INVENTADO MESA DOCE", "consentimiento": "pendiente"},
                                             {"nombre": "CIRO INVENTADO DE OTRA ELECCION", "consentimiento": "pendiente"},
                                             {"nombre": "DORA INVENTADA TARDIA", "consentimiento": "pendiente"}])
    _vota(db, a, db.puestos.find_one({"_id": origen}), 5)
    _vota(db, b, db.puestos.find_one({"_id": origen}), 12)
    _vota(db, c, db.puestos.find_one({"_id": viejo}), 4)
    (tmp_path / "puestos.cjs").write_text(GUION, encoding="utf-8")
    datos = {"origen": origen, "destino": destino, "vacio": vacio, "fuera": c, "tomado": tomado, "tardio": tardio}
    r = subprocess.run(["node", str(tmp_path / "puestos.cjs"), base, cfg.usuario, cfg.clave, json.dumps(datos)],
                       capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, (r.stdout[-3000:], r.stderr[-3000:])
    s = json.loads(r.stdout.strip().splitlines()[-1])
    assert s["errores"] == [] and s["csp"] == [], (s["errores"], s["csp"])

    # La tabla: la columna «Habitantes», con enlace a Habitantes filtrado por el puesto
    assert "Habitantes" in s["cabeza"]
    assert s["antes"]["origen"] == {"habitantes": "2", "enlace": f"/panel/personas?puesto_id={origen}", "borrar": True}
    assert s["antes"]["vacio"]["habitantes"] == "0" and s["antes"]["vacio"]["enlace"] is None

    # El diálogo de borrar: cuántos, las dos opciones y los otros puestos de la elección (el inactivo, marcado)
    d = s["dialogo"]
    assert d["titulo"] == "Borrar puesto 77-01" and d["boton"] == "Borrar puesto"
    assert d["texto"] == "2 habitantes tienen el puesto «COLEGIO INVENTADO EL ORIGEN»."
    assert d["radios"] == [["otro", True, "Pasarlos a otro puesto"], ["soltar", False, "Dejarlos sin puesto (por confirmar)"]]
    assert "77-02 · ESCUELA INVENTADA EL DESTINO" in d["opciones"] and "77-04 · SALON INVENTADO CERRADO (inactivo)" in d["opciones"]
    assert not any("77-01" in o or "77-05" in o for o in d["opciones"])
    assert s["listaOculta"] is True
    assert s["borrados"] == [f"puestos/{origen}?reasignar_a={destino}", f"puestos/{vacio}", f"puestos/{tomado}",
                             f"puestos/{tomado}?soltar=1"]
    assert "pasaron a ESCUELA INVENTADA EL DESTINO (1 con la mesa por confirmar)" in s["avisoBorrar"]
    assert s["despues"]["origen"] is None and s["despues"]["destino"]["habitantes"] == "2"
    pa, pb = db.personas.find_one({"_id": a}), db.personas.find_one({"_id": b})
    assert pa["votacion"]["puesto_id"] == pb["votacion"]["puesto_id"] == destino
    assert (pb["votacion"]["mesa"], pb["votacion"]["mesa_texto"], pb["votacion"]["estado"]) == (None, "12", "por_confirmar")
    assert s["dialogoVacio"] == {"form": False, "texto": "¿Borrar el puesto «CASETA INVENTADA SIN NADIE»?"}
    assert db.puestos.count_documents({"_id": {"$in": [origen, vacio, tomado]}}) == 0
    # Tomado con el diálogo abierto: el servidor no lo suelta sin preguntar; el diálogo vuelve con cuántos y las opciones
    assert s["toma"] == 200
    assert s["dialogoTomado"] == {"abiertos": 1, "texto": "1 habitante tiene el puesto «SALA INVENTADA TOMADA».",
                                  "radios": ["otro", "soltar"]}
    assert "quedaron sin puesto" in s["avisoTomado"]
    vt = db.personas.find_one({"_id": tardio})["votacion"]
    assert (vt["puesto_id"], vt["puesto_texto"], vt["estado"]) == (None, "SALA INVENTADA TOMADA", "por_confirmar")

    # Editar: el código se cambia y bajar las mesas avisa, sin tocar la ficha
    assert s["codigoEditable"] == {"valor": "77-02", "deshabilitado": False}
    assert s["parches"][-1]["codigo"] == "77-21" and s["parches"][-1]["mesas"] == 3
    assert "1 habitante tiene una mesa mayor que 3" in s["avisoMesas"]
    assert db.puestos.find_one({"_id": destino})["codigo"] == "77-21" and pa["votacion"]["mesa"] == 5
    assert db.personas.find_one({"_id": a})["votacion"]["mesa"] == 5

    # La ficha: el puesto de otra elección sigue elegido, marcado; el inactivo se ve como tal
    assert s["ficha"]["valor"] == str(viejo)
    assert s["ficha"]["elegido"] == "Puesto Inventado de Otra Eleccion (fuera del catálogo)"
    assert s["ficha"]["inactivos"] == [str(inactivo)]
    # Guardar solo la mesa: va con el puesto guardado y `mesa_libre` (A la escribió a mano: 12 en un puesto de 8). La
    # votación no pasa a la elección vigente: sigue en la del puesto, «por confirmar»
    assert s["fichaEstado"] == 200
    cuerpo = s["ficha_cuerpo"]
    assert (cuerpo["puesto_id"], cuerpo["donde"], cuerpo["mesa"], cuerpo["mesa_libre"]) == (viejo, "yondo", "12", True)
    vc = db.personas.find_one({"_id": c})["votacion"]
    assert (vc["puesto_id"], vc["mesa"], vc["eleccion"], vc["estado"]) == (viejo, 12, "2022-congreso", "por_confirmar")

    # En el celular
    m = s["movil"]
    assert m["desborde"] <= 0 and m["desbordeDialogo"] <= 0 and m["cerrado"] is True
    assert m["altos"] and min(m["altos"]) >= 44, m["altos"]
    assert m["chips"] >= 2  # los otros puestos de la elección, a la vista
    assert m["letra"] == "16px"
