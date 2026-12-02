"""Registradas y modificadas en Chromium, contra el panel de verdad (uvicorn, en /panel como en Railway): la tarjeta
«Actividad del equipo» y «Qué atender» del Panel, la barra de Habitantes (web/js/vistas/actividad.js) y los enlaces de
Usuarios.

El administrador ve en el Panel las fichas registradas y modificadas hoy y quién lo hizo; la cifra abre Habitantes con
la barra puesta (periodo, tipo), el mismo total, lo más reciente primero y, en cada fila, quién registró y cuál fue su
último cambio; elige a una persona del equipo y el tipo, y al quitar la barra la lista vuelve a todas las fichas por
nombre. En Usuarios, las cifras de un usuario enlazan a esa lista. El índice del Panel lleva a cada sección. En el
celular, sin desborde. Un planillero no ve la barra ni la columna, y un enlace con esos filtros se le abre sin ellos.

Cada periodo y el botón «Intervenidas» (el de defecto) llevan el total, las personas registradas o modificadas, cada
una una vez, que es registradas + modificadas (la registrada en el periodo y luego modificada va solo en
«Registradas»); el Panel trae ese total de cada periodo; y el Excel trae a todas las de la lista (también a quien
marcó «No autorizó»), con el aviso de cuántas lleva.
Sin errores de consola ni violaciones de la CSP. Solo datos inventados. Se salta si no hay Node con Playwright, salvo
en el CI."""
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from app import modelo
from conftest import CLAVE_USUARIO, crear_usuario, insertar_personas
from test_agente_navegador import _servir, requiere_navegador

GUION = r"""const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const [base, usuario, clave, usuarioP, claveP, uidP] = process.argv.slice(2);
const espera = { timeout: 25000 };
const salida = { errores: [], csp: [] };
const num = (t) => Number(String(t || '').replace(/\D/g, ''));

(async () => {
  const nav = await chromium.launch();
  async function entrar(u, c, viewport, movil = false) {
    const ctx = await nav.newContext({ viewport, hasTouch: movil, isMobile: movil });
    await ctx.addInitScript(() => {
      window.__csp = [];
      document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));
    });
    await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, (r) => r.abort());
    const page = await ctx.newPage();
    page.on('pageerror', (e) => salida.errores.push(String(e)));
    page.on('console', (m) => { if (m.type() === 'error' && !/401|403|Failed to load resource|fonts\.g/.test(m.text())) salida.errores.push(m.text()); });
    await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
    await page.fill('#f-login [name=usuario]', u);
    await page.fill('#f-login [name=clave]', c);
    await page.click('#f-login button[type=submit]');
    await page.waitForSelector('#app #vista > .vista', espera);
    return { ctx, page };
  }
  const filas = (page) => page.waitForFunction(() => document.querySelector('#filas tr[data-id]') && !document.querySelector('#filas .esqueleto-fila'), null, espera);
  const lista = (page) => page.evaluate(() => ({
    ruta: location.pathname + location.search,
    total: document.querySelector('#total').textContent,
    orden: document.querySelector('#orden').value,
    periodo: document.querySelector('#actividad [data-periodo][aria-pressed="true"]')?.dataset.periodo ?? null,
    tipo: document.querySelector('#actividad [data-tipo][aria-pressed="true"]')?.dataset.tipo ?? null,
    por: document.querySelector('#actividad [data-por][aria-pressed="true"]')?.dataset.por ?? null,
    las_dos: document.querySelector('#actividad [data-tipo=""] b')?.textContent ?? null,
    chips: Object.fromEntries([...document.querySelectorAll('#actividad [data-periodo]')].map((b) => [b.dataset.periodo, b.querySelector('.af-total')?.textContent ?? null])),
    detalle: !document.querySelector('#actividad .af-detalle').hidden,
    personas: [...document.querySelectorAll('#actividad [data-por]:not([data-por=""])')].map((b) => b.textContent.replace(/\s+/g, ' ').trim()),
    registros: [...document.querySelectorAll('#filas td[data-titulo="Registro y cambios"]')].map((c) => c.textContent.replace(/\s+/g, ' ').trim()),
  }));

  // ── El Panel del administrador: la actividad de hoy, qué atender y el índice ──
  const a = await entrar(usuario, clave, { width: 1400, height: 900 });
  await a.page.waitForSelector('#actividad-equipo:not([aria-busy]) .act-n', espera);
  salida.panel = await a.page.evaluate(() => ({
    cifras: [...document.querySelectorAll('#actividad-equipo .act-cifra')].map((x) => [x.querySelector('.act-n').textContent, x.querySelector('.act-t').textContent.trim(), x.getAttribute('href')]),
    quien: [...document.querySelectorAll('#actividad-equipo .act-lista li')].map((x) => x.textContent.replace(/\s+/g, ' ').trim()),
    dias: document.querySelectorAll('#actividad-equipo .serie-dia').length,
    distintas: [document.querySelector('#actividad-equipo .act-distintas')?.textContent.replace(/\s+/g, ' ').trim(), document.querySelector('#actividad-equipo .act-distintas')?.getAttribute('href')],
    periodos: [...document.querySelectorAll('#actividad-equipo .act-periodos tbody tr')].map((tr) => [...tr.children].map((c) => c.textContent.replace(/\s+/g, ' ').trim())),
    enlaces_periodo: [...document.querySelectorAll('#actividad-equipo .act-periodos tbody tr:nth-child(2) a')].map((x) => x.getAttribute('href')),
    atender: [...document.querySelectorAll('.atender a')].map((x) => [x.querySelector('.atender-t b').textContent, x.getAttribute('href')]),
    secciones: [...document.querySelectorAll('#indice-panel [data-ir-a]')].map((b) => b.dataset.irA),
    kpi_acento: !!document.querySelector('.kpi.acento'),
    vacias: [...document.querySelectorAll('.seccion-panel .tarjeta')].filter((t) => !t.textContent.trim()).length,
  }));
  await a.page.click('#indice-panel [data-ir-a="territorio"]');
  salida.indice = await a.page.evaluate(() => document.activeElement?.id);
  // La cifra de registradas abre Habitantes con la barra puesta
  await a.page.click('#actividad-equipo .act-cifra');
  await a.page.waitForSelector('#actividad [data-periodo="hoy"][aria-pressed="true"]', espera);
  await filas(a.page);
  await a.page.waitForSelector('#actividad [data-por]:not([data-por=""])', espera);
  salida.registradas = await lista(a.page);
  // Una persona del equipo
  await a.page.click(`#actividad [data-por="${uidP}"]`);
  await a.page.waitForFunction(() => /cambio_por=/.test(location.search), null, espera);
  await filas(a.page);
  salida.de_ana = await lista(a.page);
  // Las modificadas de todo el equipo
  await a.page.click('#actividad [data-por=""]');
  await a.page.click('#actividad [data-tipo="actualizado"]');
  await a.page.waitForFunction(() => /cambio_tipo=actualizado/.test(location.search) && !/cambio_por=/.test(location.search), null, espera);
  await filas(a.page);
  salida.modificadas = await lista(a.page);
  // «Elegir fechas» muestra los dos campos con el rango puesto
  await a.page.click('#actividad [data-periodo="fechas"]');
  salida.fechas = await a.page.evaluate(() => ({ visibles: !document.querySelector('#actividad .af-fechas').hidden,
    valores: [...document.querySelectorAll('#actividad [data-af]')].map((i) => i.value) }));
  // «7 días» con «Intervenidas»: la ficha registrada y después modificada cuenta una sola vez, en «Registradas»
  await a.page.click('#actividad [data-periodo="7d"]');
  await a.page.click('#actividad [data-tipo=""]');
  await a.page.waitForFunction(() => !/cambio_tipo=/.test(location.search)
    && document.querySelector('#actividad [data-periodo="7d"][aria-pressed="true"]')
    && document.querySelector('#actividad [data-tipo=""][aria-pressed="true"] b'), null, espera);
  await filas(a.page);
  salida.siete = { ...await lista(a.page),
    cifras: await a.page.evaluate(() => [...document.querySelectorAll('#actividad [data-tipo]')].map((b) => b.textContent.replace(/\s+/g, ' ').trim())) };
  // El Excel de esa lista: trae a todas (también a quien marcó «No autorizó») y el aviso dice cuántas lleva
  const [descarga] = await Promise.all([a.page.waitForEvent('download', espera), a.page.click('#exportar')]);
  await a.page.waitForSelector('#avisos .aviso', espera);
  salida.excel = { aviso: await a.page.textContent('#avisos .aviso'), archivo: descarga.suggestedFilename() };
  // Sin la barra: todas las fichas, por nombre
  await a.page.click('#actividad [data-periodo=""]');
  await a.page.waitForFunction(() => !/cambio_/.test(location.search), null, espera);
  await filas(a.page);
  salida.todas = await lista(a.page);
  // Usuarios: las cifras de la fila enlazan a esas fichas
  await a.page.goto(base + '/usuarios', { waitUntil: 'domcontentloaded' });
  await a.page.waitForSelector('.tabla-usuarios tr[data-fila]', espera);
  salida.usuarios = await a.page.evaluate((uid) => [...document.querySelectorAll(`.tabla-usuarios tr[data-fila="${uid}"] td a[href*="cambio_por"]`)].map((x) => [x.textContent, x.getAttribute('href')]), uidP);
  // Usuarios no lleva ninguna aclaración sobre cómo se cuenta: solo las cifras de cada usuario
  salida.nota = await a.page.evaluate(() => !!document.querySelector('#nota-actualizadas'));
  salida.csp.push(...await a.page.evaluate(() => window.__csp));
  await a.ctx.close();

  // ── En el celular: sin desborde, la barra en una fila que se desliza ──
  const m = await entrar(usuario, clave, { width: 390, height: 844 }, true);
  await m.page.waitForSelector('#actividad-equipo:not([aria-busy]) .act-n', espera);
  salida.movil_panel = await m.page.evaluate(() => ({ desborde: document.documentElement.scrollWidth - innerWidth,
    distintas: (() => { const r = document.querySelector('#actividad-equipo .act-distintas').getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; })(),
    tabla_cabe: document.querySelector('#actividad-equipo .act-periodos').getBoundingClientRect().right <= document.querySelector('#actividad-equipo .act-hoy').getBoundingClientRect().right + 0.5,
    dias: [...document.querySelectorAll('.serie-dia')].filter((d) => d.getClientRects().length).map((d) => Math.round(d.getBoundingClientRect().width)) }));
  await m.page.goto(base + '/personas', { waitUntil: 'domcontentloaded' });
  await m.page.waitForSelector('#actividad .af-total', espera);
  await m.page.tap('#actividad [data-periodo="hoy"]');
  await filas(m.page);
  await m.page.waitForSelector('#actividad [data-tipo=""] b', espera);
  salida.movil_personas = await m.page.evaluate(() => ({ desborde: document.documentElement.scrollWidth - innerWidth,
    total_hoy: document.querySelector('#actividad [data-periodo="hoy"] .af-total').textContent,
    tipos: [...document.querySelectorAll('#actividad [data-tipo]')].map((b) => [b.textContent.replace(/\s+/g, ' ').trim(), Math.round(b.getBoundingClientRect().height)]),
    chips: [...document.querySelectorAll('#actividad .af-chip')].filter((b) => b.getClientRects().length).map((b) => Math.round(b.getBoundingClientRect().height)),
    periodo: document.querySelector('#actividad [data-periodo][aria-pressed="true"]')?.dataset.periodo }));
  salida.csp.push(...await m.page.evaluate(() => window.__csp));
  await m.ctx.close();

  // ── El planillero: ni barra ni columna; un enlace con esos filtros se abre sin ellos ──
  const p = await entrar(usuarioP, claveP, { width: 1400, height: 900 });
  await p.page.goto(base + '/personas?cambio_desde=2026-01-01&cambio_por=0', { waitUntil: 'domcontentloaded' });
  await filas(p.page);
  salida.planillero = await p.page.evaluate(() => ({ barra: !!document.querySelector('#actividad'),
    columna: !!document.querySelector('#filas td[data-titulo="Registro y cambios"]'), ruta: location.search,
    orden: [...document.querySelectorAll('#orden option')].map((o) => o.value), filas: document.querySelectorAll('#filas tr[data-id]').length }));
  salida.csp.push(...await p.page.evaluate(() => window.__csp));
  await p.ctx.close();
  console.log(JSON.stringify(salida));
  await nav.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.fixture
def panel(cfg, tmp_path):
    with _servir(cfg, tmp_path) as servido:
        yield servido


def _ts(horas_atras: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=horas_atras)).replace(microsecond=0).isoformat()


@requiere_navegador
def test_registradas_y_modificadas_en_el_panel_habitantes_y_usuarios(panel, cfg, tmp_path):
    base, app, sembradas, _ = panel
    db = app.state.db
    # Lo sembrado «hace unos minutos» tiene que caer en el día de hoy de Colombia
    ahora = datetime.now(modelo.ZONA)
    if ahora - ahora.replace(hour=0, minute=0, second=0, microsecond=0) < timedelta(minutes=10) or (
            ahora.hour == 23 and ahora.minute >= 54):
        pytest.skip("muy cerca de la medianoche de Colombia: lo sembrado quedaría en dos días")
    hoy = modelo.hoy_local().isoformat()
    ana = crear_usuario(db, "planillero", usuario="ana.campo", nombre="ANA INVENTADA DEL CAMPO")
    autor = {"uid": ana["_id"], "usuario": "ana.campo", "rol": "planillero"}
    # Las 3 personas de la siembra, de hace un mes (el servidor las crea «ahora»): que no cuenten como de hoy
    viejo = (datetime.now(timezone.utc) - timedelta(days=30)).replace(microsecond=0).isoformat()
    db.personas.update_many({"_id": {"$in": sembradas}}, {"$set": {"creado_en": viejo, "actualizado_en": viejo}})
    # Dos fichas que ana registró hace unos minutos (hoy en Colombia) y una vieja que el administrador editó
    nuevas = insertar_personas(db, [{"nombre": "OLEGARIA INVENTADA UNO", "consentimiento": "si"},
                                    {"nombre": "OLEGARIA INVENTADA DOS", "consentimiento": "si"}])
    for i, pid in enumerate(nuevas):
        cuando = _ts(0.02 * (i + 1))
        db.personas.update_one({"_id": pid}, {"$set": {"creado_en": cuando, "actualizado_en": cuando, "creado_por": autor}})
        db.auditoria.insert_one({"ts": cuando, "usuario": "ana.campo", "uid": ana["_id"], "rol": "planillero", "accion": "crear",
                                 "entidad": "persona", "entidad_id": pid, "campos": ["nombre"], "completados": []})
    editada = sembradas[0]
    cuando = _ts(0.01)
    db.personas.update_one({"_id": editada}, {"$set": {"actualizado_en": cuando,
                                                         "actualizado_por": {"uid": 0, "usuario": cfg.usuario, "ts": cuando}}})
    db.auditoria.insert_one({"ts": cuando, "usuario": cfg.usuario, "uid": 0, "rol": "admin", "accion": "editar",
                             "entidad": "persona", "entidad_id": editada, "campos": ["telefono", "direccion"]})
    # Otra de las viejas, registrada hace tres días y editada al día siguiente: en «7 días» (y en «30 días») está solo
    # en «Registradas». Marcó «No autorizó»: la barra, la lista y el Excel la cuentan igual
    en_ambas = sembradas[1]
    db.personas.update_one({"_id": en_ambas}, {"$set": {
        "creado_en": _ts(72), "actualizado_en": _ts(48), "consentimiento": "no",
        "actualizado_por": {"uid": 0, "usuario": cfg.usuario, "ts": _ts(48)}}})
    db.auditoria.insert_one({"ts": _ts(48), "usuario": cfg.usuario, "uid": 0, "rol": "admin", "accion": "editar",
                             "entidad": "persona", "entidad_id": en_ambas, "campos": ["sexo"]})
    (tmp_path / "actividad.cjs").write_text(GUION, encoding="utf-8")
    r = subprocess.run(["node", str(tmp_path / "actividad.cjs"), base, cfg.usuario, cfg.clave, "ana.campo", CLAVE_USUARIO,
                        str(ana["_id"])], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, (r.stdout[-3000:], r.stderr[-3000:])
    s = json.loads(r.stdout.strip().splitlines()[-1])
    assert s["errores"] == [] and s["csp"] == [], (s["errores"], s["csp"])

    # El Panel: 2 registradas y 1 modificada hoy, con su enlace; quién; la serie de 14 días; qué atender y el índice
    pn = s["panel"]
    assert [c[:2] for c in pn["cifras"]] == [["2", "registradas"], ["1", "modificadas"]], pn["cifras"]
    assert f"cambio_tipo=creado&cambio_desde={hoy}&cambio_hasta={hoy}" in pn["cifras"][0][2]
    assert "cambio_tipo=actualizado" in pn["cifras"][1][2]
    assert len(pn["quien"]) == 2 and any(q.startswith("ana.campo") and "2 registradas y 0 modificadas" in q for q in pn["quien"])
    assert any(q.startswith(cfg.usuario) and "0 registradas y 1 modificadas" in q for q in pn["quien"]), pn["quien"]
    assert pn["dias"] == 14 and pn["kpi_acento"] and pn["vacias"] == 0
    assert pn["atender"] and all(h.startswith("/panel/") for _, h in pn["atender"]), pn["atender"]
    assert pn["secciones"][:2] == ["hoy", "base"] and "territorio" in pn["secciones"] and s["indice"] == "t-territorio"

    # El total de hoy (2 registradas + 1 modificada) con su enlace a «Intervenidas», y el de cada periodo: en 7 y en 30
    # días, 3 registradas + 1 modificada = 4 (la registrada hace tres días y editada después va solo en registradas)
    assert pn["distintas"][0] == "3 intervenidas hoy", pn["distintas"]
    assert f"cambio_desde={hoy}&cambio_hasta={hoy}" in pn["distintas"][1] and "cambio_tipo" not in pn["distintas"][1]
    assert pn["periodos"] == [["Ayer", "0", "0", "0"], ["Últimos 7 días", "3", "1", "4"], ["Últimos 30 días", "3", "1", "4"]]
    assert ["cambio_tipo=creado" in h for h in pn["enlaces_periodo"]] == [True, False, False]
    assert "cambio_tipo=actualizado" in pn["enlaces_periodo"][1] and "cambio_tipo" not in pn["enlaces_periodo"][2]

    # Habitantes desde la cifra: el periodo y el tipo puestos, el mismo total, lo más reciente primero y quién registró
    reg = s["registradas"]
    assert (reg["periodo"], reg["tipo"], reg["por"], reg["orden"], reg["detalle"]) == ("hoy", "creado", "", "creado", True)
    assert reg["total"].startswith("2 personas") and f"cambio_desde={hoy}" in reg["ruta"]
    assert len(reg["registros"]) == 2 and all("Registrada" in x and "ana.campo" in x for x in reg["registros"])
    assert any(x.startswith("ana.campo") and "2 registradas y 0 modificadas" in x for x in reg["personas"]), reg["personas"]
    # «Intervenidas» lleva el total del periodo, y cada chip de periodo también
    assert reg["las_dos"] == "3" and reg["chips"] == {"": None, "hoy": "3", "ayer": "0", "7d": "4", "30d": "4", "fechas": None}, reg
    # Una persona del equipo
    de_ana = s["de_ana"]
    assert de_ana["por"] == str(ana["_id"]) and de_ana["total"].startswith("2 personas")
    assert f"cambio_por={ana['_id']}" in de_ana["ruta"]
    assert de_ana["las_dos"] == "2", de_ana
    # Las modificadas: la que editó el administrador, con qué cambió
    mod = s["modificadas"]
    assert (mod["tipo"], mod["por"], mod["orden"]) == ("actualizado", "", "reciente") and mod["total"].startswith("1 persona ")
    assert len(mod["registros"]) == 1 and "Modificada" in mod["registros"][0] and cfg.usuario in mod["registros"][0]
    assert "Editó teléfono, dirección" in mod["registros"][0], mod["registros"]
    assert s["fechas"] == {"visibles": True, "valores": [hoy, hoy]}
    # «7 días» con «Intervenidas»: la lista trae las 4 personas, 3 registradas + 1 modificada
    siete = s["siete"]
    assert siete["cifras"] == ["Intervenidas 4", "Registradas 3", "Modificadas 1"], siete["cifras"]
    assert (siete["periodo"], siete["tipo"], siete["las_dos"]) == ("7d", "", "4") and siete["total"].startswith("4 personas")
    assert "cambio_tipo" not in siete["ruta"] and len(siete["registros"]) == 4
    # El Excel de esa lista trae a las 4, también a la que marcó «No autorizó», y el aviso lo dice
    assert s["excel"]["aviso"] == "Excel con 4 personas (quedó registrada en la auditoría).", s["excel"]
    assert s["excel"]["archivo"].endswith(".xlsx")
    exportada = json.loads(db.auditoria.find_one({"accion": "exportar"}, sort=[("_id", -1)])["detalle"])
    assert (exportada["filas"], exportada["excluidas_sin_autorizacion"]) == (4, 0)
    # Sin la barra
    todas = s["todas"]
    assert (todas["periodo"], todas["orden"], todas["detalle"]) == ("", "nombre", False) and todas["total"].startswith("5 personas")
    assert "cambio_" not in todas["ruta"]
    # Usuarios: «Creadas» de ana enlaza a sus fichas registradas en el periodo
    assert s["usuarios"] and s["usuarios"][0][0] == "2", s["usuarios"]
    assert "cambio_tipo=creado" in s["usuarios"][0][1] and f"cambio_por={ana['_id']}" in s["usuarios"][0][1]
    assert s["nota"] is False

    # El celular: sin desborde, cada día de la serie y cada chip de la barra son blancos de 44 px
    assert s["movil_panel"]["desborde"] <= 0 and 5 <= len(s["movil_panel"]["dias"]) <= 7
    assert all(w >= 44 for w in s["movil_panel"]["dias"]), s["movil_panel"]
    # El enlace al total de hoy también es un blanco de 44 px, y la tabla de periodos cabe en la tarjeta
    assert min(s["movil_panel"]["distintas"]) >= 44 and s["movil_panel"]["tabla_cabe"], s["movil_panel"]
    mp = s["movil_personas"]
    assert mp["desborde"] <= 0 and mp["periodo"] == "hoy" and mp["chips"] and all(h >= 44 for h in mp["chips"]), mp
    assert mp["total_hoy"] == "3", mp
    assert [t for t, _ in mp["tipos"]] == ["Intervenidas 3", "Registradas 2", "Modificadas 1"] and all(h >= 44 for _, h in mp["tipos"]), mp

    # El planillero: sin barra, sin columna y sin el orden «registrados recientemente»; los filtros del enlace se quitan
    pl = s["planillero"]
    assert pl["barra"] is False and pl["columna"] is False and "cambio_" not in pl["ruta"] and pl["filas"] == 5
    assert "creado" not in pl["orden"]
