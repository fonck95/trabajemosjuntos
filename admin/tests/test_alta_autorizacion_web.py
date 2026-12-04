"""El alta trae la autorización ya respondida: quien se registra aceptó la autorización de datos en un paso previo.

* «Nueva persona» y «Nuevo votante» (los botones de Habitantes) abren con «Sí autoriza» marcado, el detalle a la vista,
  el medio «Formulario» y los canales sin marcar; guardar sin tocarla manda ese «sí». Se puede cambiar: con «No
  autoriza» se manda el «no». Marcarla no cuenta como escrito: «Cancelar» cierra sin preguntar.
* A, K y P por igual (P también tiene «Formulario» entre sus medios), en el computador y en el celular (chips de 44 px,
  sin desborde).
* «Completar» (una ficha que ya existe) no trae nada marcado.

Sin MongoDB: el navegador abre Habitantes y la API se responde aquí. Solo personas inventadas."""
import json
import subprocess

import pytest

from app import acceso
from test_agente_mapa import requiere_navegador
from test_formularios_datos import panel_sin_base  # noqa: F401 (fixture)

GUION = r"""// Uso: node <guion> <url del panel> <rol> <permisos en JSON> <movil: 0|1>
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const [base, rol, permisos, movil] = process.argv.slice(2);
(async () => {
  const b = await chromium.launch();
  const page = await b.newPage(movil === '1'
    ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }
    : { viewport: { width: 1280, height: 900 } });
  const errores = [], altas = [];
  page.on('pageerror', (e) => errores.push(e.message));
  const json = (cuerpo, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(cuerpo) });
  const cat = { lugares: [{ id: 1, nombre: 'EL PRADO', tipo: 'barrio', zona: 'urbana' }], puestos: [], etiquetas: [], campos: [] };
  await page.route('**/api/catalogos**', (r) => r.fulfill(json(cat)));
  await page.route('**/api/personas?**', (r) => r.fulfill(json({ total: 0, pagina: 1, por_pagina: 50, filas: [] })));
  await page.route('**/api/lideres', (r) => r.fulfill(json({ personas_con_varios: 0, lideres: [] })));
  await page.route('**/api/parecidas?**', (r) => r.fulfill(json([])));
  await page.route('**/api/personas', (r) => {
    if (r.request().method() !== 'POST') return r.continue();
    const c = r.request().postDataJSON();
    altas.push(c);
    return r.fulfill(json({ id: 70 + altas.length, nombre: c.nombre }, 201));
  });
  await page.goto(base + '/', { waitUntil: 'networkidle' });
  const src = await page.evaluate(() => document.querySelector('script[type=module]').src);
  await page.evaluate(async ([rol, permisos, src]) => {
    const a = await import(new URL('api.js', src).href);
    a.sesion.rol = rol;
    a.sesion.permisos = JSON.parse(permisos);
    const m = await import(new URL('vistas/personas.js', src).href);
    const el = document.createElement('div');
    el.id = 'prueba-habitantes';
    document.body.append(el);
    window.idas = [];
    await m.vistaPersonas(el, { q: new URLSearchParams(), ir(r) { window.idas.push(r); } });
  }, [rol, permisos, src]);
  await page.waitForSelector('#prueba-habitantes #filas');
  const tocar = (sel) => (movil === '1' ? page.tap(sel) : page.click(sel));
  const abiertos = () => page.$$eval('dialog[open]', (xs) => xs.length);
  // Lo que trae el bloque de la autorización de un formulario
  const autorizacion = (form) => page.evaluate((form) => {
    const f = document.querySelector(form);
    const medio = f.querySelector('[name=aut_medio]');
    const chip = medio?.parentElement.querySelector(`.opciones-lista button[data-opcion="${medio.value}"]`);
    const ancho = document.documentElement.scrollWidth > window.innerWidth + 1
      || [...document.querySelectorAll('dialog[open]')].some((d) => d.scrollWidth > d.clientWidth + 1);
    return {
      opciones: [...f.querySelectorAll('[name=aut_estado]')].map((x) => x.value),
      marcada: f.querySelector('[name=aut_estado]:checked')?.value ?? null,
      detalle_visible: !f.querySelector('[data-aut-si]').hidden,
      medio: medio?.value ?? null,
      chip_medio: chip ? (chip.getAttribute('aria-checked') || chip.getAttribute('aria-pressed')) : null,
      canales: [...f.querySelectorAll('[name=aut_canal]:checked')].map((x) => x.value),
      altos: [...f.querySelectorAll('label.chip.opcion:has(> [name=aut_estado])')].map((x) => x.getBoundingClientRect().height),
      desborde: ancho,
    };
  }, form);
  const v = { formularios: {} };
  for (const boton of ['nueva', 'nuevo-votante']) {
    const r = {};
    // Abrir y cancelar sin tocar nada: la autorización marcada no cuenta como escrito
    await tocar(`#prueba-habitantes #${boton}`);
    await page.waitForSelector('#f-nueva');
    r.titulo = await page.$eval('dialog[open] .cab h2', (x) => x.textContent.trim());
    r.al_abrir = await autorizacion('#f-nueva');
    await tocar('dialog[open] .pie [data-cerrar]');
    await page.waitForFunction(() => !document.querySelector('#f-nueva'), null, { timeout: 5000 });
    r.abiertos_tras_cancelar = await abiertos();
    // Guardar sin tocar la autorización
    await tocar(`#prueba-habitantes #${boton}`);
    await page.waitForSelector('#f-nueva');
    await page.fill('#f-nueva [name=nombre]', `PERSONA INVENTADA ${boton.toUpperCase()} SI`);
    await tocar('dialog[open] #guardar');
    await page.waitForFunction(() => !document.querySelector('#f-nueva'), null, { timeout: 10000 });
    r.alta_si = altas[altas.length - 1];
    // Cambiarla a «No autoriza»
    await tocar(`#prueba-habitantes #${boton}`);
    await page.waitForSelector('#f-nueva');
    await page.fill('#f-nueva [name=nombre]', `PERSONA INVENTADA ${boton.toUpperCase()} NO`);
    await tocar('#f-nueva label.chip.opcion:has(> [name=aut_estado][value=no])');
    r.tras_no = await autorizacion('#f-nueva');
    await tocar('dialog[open] #guardar');
    await page.waitForFunction(() => !document.querySelector('#f-nueva'), null, { timeout: 10000 });
    r.alta_no = altas[altas.length - 1];
    v.formularios[boton] = r;
  }
  // «Completar» una ficha que ya existe y no ha respondido: nada marcado
  await page.evaluate(async ([cat, src]) => {
    const m = await import(new URL('vistas/comunes.js', src).href);
    m.dialogoCompletar({ id: 9, nombre: 'CARLOS INVENTADO', lugar_id: 1, lugar_nombre: 'EL PRADO', zona: 'urbana',
      consentimiento: 'pendiente', faltan: ['autorizacion'], votacion: null, lideres: [], no_disponible: {} }, cat);
  }, [cat, src]);
  await page.waitForSelector('#f-completar');
  v.completar = await autorizacion('#f-completar');
  v.idas = await page.evaluate(() => window.idas);
  v.errores = errores;
  console.log(JSON.stringify(v));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""

CASOS = [
    ("admin", ["*"], "0"),
    ("coordinador", ["*"], "0"),
    ("planillero", sorted(acceso.PERMISOS["planillero"]), "0"),
    ("admin", ["*"], "1"),
    ("planillero", sorted(acceso.PERMISOS["planillero"]), "1"),
]

SI_PREVIO = {"estado": "si", "medio": "formulario", "canales": [], "evidencia": None, "mayor_declarado": False}


def _correr(panel, tmp_path, rol, permisos, movil) -> dict:
    guion = tmp_path / "alta_autorizacion.cjs"
    guion.write_text(GUION, encoding="utf-8")
    r = subprocess.run(["node", str(guion), panel, rol, json.dumps(permisos), movil],
                       capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, (r.stdout[-3000:], r.stderr[-3000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


@requiere_navegador
@pytest.mark.parametrize("rol,permisos,movil", CASOS,
                         ids=[f"{c[0]}-{'celular' if c[2] == '1' else 'computador'}" for c in CASOS])
def test_el_alta_trae_si_autoriza_marcado(panel_sin_base, tmp_path, rol, permisos, movil):
    v = _correr(panel_sin_base, tmp_path, rol, permisos, movil)
    assert v["errores"] == []
    opciones = ["si", "no", "pendiente"] if rol != "planillero" else ["si", "no"]
    titulos = {"nueva": "Nueva persona", "nuevo-votante": "Nuevo votante"}
    for boton, r in v["formularios"].items():
        assert r["titulo"] == titulos[boton]
        a = r["al_abrir"]
        # «Sí autoriza» marcado, con el detalle a la vista, el medio «Formulario» y ningún canal
        assert (a["opciones"], a["marcada"], a["detalle_visible"], a["medio"], a["canales"]) == (
            opciones, "si", True, "formulario", []), (boton, a)
        assert a["desborde"] is False
        if movil == "1":
            assert a["chip_medio"] == "true", (boton, a)  # en el celular, el chip del medio sale elegido
            assert all(h >= 44 for h in a["altos"]), (boton, a["altos"])
        assert r["abiertos_tras_cancelar"] == 0  # cancelar no pregunta «¿Descartar lo escrito?»
        # Guardar sin tocarla manda ese «sí»; el votante, con Votante marcado
        assert r["alta_si"]["autorizacion"] == SI_PREVIO, (boton, r["alta_si"])
        assert r["alta_si"].get("votante") is (True if boton == "nuevo-votante" else None)
        # Se puede cambiar: «No autoriza» esconde el detalle y manda el «no»
        assert (r["tras_no"]["marcada"], r["tras_no"]["detalle_visible"]) == ("no", False)
        assert r["alta_no"]["autorizacion"] == {"estado": "no"}
    assert len(v["idas"]) == 4
    # «Completar» una ficha que ya existe: nada marcado
    c = v["completar"]
    assert (c["marcada"], c["detalle_visible"], c["opciones"]) == (None, False, ["si", "no"])
