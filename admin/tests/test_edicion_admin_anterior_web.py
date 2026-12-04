"""La ficha de A y K, en el computador y en el celular:

* Una cédula que otra ficha tiene como anterior (409 `cedula_anterior_de_otra`) abre un solo diálogo con «Unir con esa
  ficha» y «Es otra persona: tomarla»; tomarla reenvía lo mismo con `tomar_anterior`.
* Con los datos sensibles apagados, A y K siguen viendo el bloque si hay valores guardados, solo con «Ver valores» y
  «Borrar el dato» (sin valores nuevos). El planillero no lo ve.
* La ayuda de Ajustes nombra la opción que existe en la ficha.

Sin MongoDB: el navegador abre la ficha del panel y la API se responde aquí. Solo personas inventadas."""
import json
import subprocess
from pathlib import Path

import pytest

from app import acceso, proyeccion
from test_agente_mapa import requiere_navegador
from test_formularios_datos import panel_sin_base  # noqa: F401 (fixture)

WEB = Path(__file__).resolve().parents[1] / "web" / "js" / "vistas"

GUION = r"""// Uso: node <guion> <url del panel> <rol> <permisos en JSON> <editables en JSON> <movil: 0|1>
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const [base, rol, permisos, editables, movil] = process.argv.slice(2);
const adm = rol !== 'planillero';
(async () => {
  const b = await chromium.launch();
  const page = await b.newPage(movil === '1'
    ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }
    : { viewport: { width: 1280, height: 900 } });
  const errores = [], pedidos = [];
  page.on('pageerror', (e) => errores.push(e.message));
  const json = (cuerpo, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(cuerpo) });
  let ficha = { id: 9, nombre: 'SATURNINA INVENTADA SIN CEDULA', lugar_id: 1, lugar_nombre: 'EL PRADO', zona: 'urbana',
    cedula: null, tipo_documento: 'CC', cedulas_anteriores: [], consentimiento: 'si', faltan: [], votacion: null,
    no_disponible: {}, etiquetas: [], acercamientos: [], reuniones: [], situacion: null, requiere_actualizacion: null,
    telefono: '3001112233', telefonos: [{ numero: '3001112233', tipo: 'celular', estado: 'sin_verificar', fuentes: ['panel'] }],
    sensibles_autorizados: ['etnia'], sensibles_registrados: ['victima'], editables: JSON.parse(editables) };
  // Los datos sensibles están apagados, con un valor guardado de antes
  const catalogo = { lugares: [{ id: 1, nombre: 'EL PRADO', tipo: 'barrio', zona: 'urbana' }], puestos: [], etiquetas: [],
    campos: [], sensibles_activos: false };
  await page.route(/\/api\/(personas\/9|catalogos|insignias)(\/|\?|$)/, (r) => {
    const q = r.request(), u = new URL(q.url()), m = q.method();
    const ruta = u.pathname + u.search;
    const c = m === 'GET' || m === 'DELETE' ? null : q.postDataJSON();
    if (m !== 'GET') pedidos.push({ m, ruta, c });
    if (ruta.startsWith('/api/catalogos')) return r.fulfill(json(catalogo));
    if (ruta === '/api/insignias') return r.fulfill(json({}));
    if (ruta === '/api/personas/9/sensibles') return r.fulfill(json({ sensibles: { victima: 'Sí' }, autorizados: [] }));
    if (m === 'PATCH') {
      if (c.cedula === '90000888' && !c.tomar_anterior) return r.fulfill(json({ detail: { mensaje: 'Esa cédula es una anterior de OTRA PERSONA INVENTADA', codigo: 'cedula_anterior_de_otra', id: 12, nombre: 'OTRA PERSONA INVENTADA', lugar: 'EL PRADO' } }, 409));
      const { base: _b, tomar_anterior: _t, sensibles, ...resto } = c;
      ficha = { ...ficha, ...resto, ...(sensibles ? { sensibles_registrados: [] } : {}) };
    }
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
  const hay = (sel) => page.$$eval(sel, (xs) => xs.length);
  const hasta = async (n) => { for (let i = 0; i < 100 && pedidos.length < n; i++) await page.waitForTimeout(50); };
  const tranquila = () => page.waitForFunction(() => !document.querySelector('dialog[open]')
    && document.querySelector('#prueba-ficha #estado-form')?.textContent.trim() === '', null, { timeout: 5000 });
  const v = { sensibles: await hay(`${f} details[data-bloque="sensibles"]`) };
  if (!adm) {
    v.pedidos = pedidos;
    v.errores = errores;
    console.log(JSON.stringify(v));
    await b.close();
    return;
  }
  // El bloque sensible con el ajuste apagado: solo la categoría guardada, sin valores nuevos, y «Ver valores»
  const d = `${f} details[data-bloque="sensibles"]`;
  await page.click(`${d} > summary`);
  v.selects = await page.$$eval(`${d} select`, (xs) => xs.map((x) => [x.name, [...x.options].map((o) => o.value), x.disabled]));
  await page.click(`${d} [data-ver-sensibles]`);
  await page.waitForSelector(`${d} #valores-sensibles b`);
  v.valores = await page.$eval(`${d} #valores-sensibles`, (x) => x.textContent);
  const sel = `${d} select[name="sens_victima"]`;
  if (await page.$eval(sel, (x) => x.classList.contains('con-chips'))) await page.click(`${sel} ~ .opciones-lista button[data-opcion="-"]`);
  else await page.selectOption(sel, '-');
  await page.$eval(f, (x) => x.requestSubmit());
  await hasta(1);
  await tranquila();
  // La cédula anterior de otra ficha: un diálogo; «Unir con esa ficha» une y no vuelve a mandar la cédula
  await page.fill(`${f} [name=cedula]`, '90000888');
  await page.$eval(f, (x) => x.requestSubmit());
  await page.waitForSelector('dialog[open] [data-tomar-otra]');
  v.texto = await page.$eval('dialog[open] .cuerpo', (x) => x.textContent.replace(/\s+/g, ' ').trim());
  v.botones = await page.$$eval('dialog[open] .pie .btn', (xs) => xs.map((x) => x.textContent.trim()));
  v.altos = await page.$$eval('dialog[open] .pie .btn', (xs) => xs.map((x) => x.getBoundingClientRect().height));
  v.desborde = await page.$eval('dialog[open]', (x) => x.scrollWidth > x.clientWidth + 1 || document.documentElement.scrollWidth > window.innerWidth + 1);
  await page.click('dialog[open] [data-unir-otra]');
  await hasta(3);
  await tranquila();
  // «Es otra persona: tomarla»: lo mismo con tomar_anterior
  await page.fill(`${f} [name=cedula]`, '90000888');
  await page.$eval(f, (x) => x.requestSubmit());
  await page.waitForSelector('dialog[open] [data-tomar-otra]');
  await page.click('dialog[open] [data-tomar-otra]');
  await hasta(5);
  await tranquila();
  v.cedula = await page.$eval(`${f} [name=cedula]`, (x) => x.value);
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


def _correr(panel, tmp_path, rol, permisos, editables, movil) -> dict:
    guion = tmp_path / "anterior.cjs"
    guion.write_text(GUION, encoding="utf-8")
    r = subprocess.run(["node", str(guion), panel, rol, json.dumps(permisos), json.dumps(editables), movil],
                       capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, (r.stdout[-3000:], r.stderr[-3000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


@requiere_navegador
@pytest.mark.parametrize("movil", ["0", "1"], ids=["computador", "celular"])
@pytest.mark.parametrize("rol,permisos,editables", CASOS, ids=[c[0] for c in CASOS])
def test_anterior_de_otra_ficha_y_sensibles_apagados(panel_sin_base, tmp_path, rol, permisos, editables, movil):
    v = _correr(panel_sin_base, tmp_path, rol, permisos, editables, movil)
    assert v["errores"] == []
    if rol == "planillero":
        assert v["sensibles"] == 0 and v["pedidos"] == []
        return
    # Sensibles apagados: solo la categoría guardada, con «Sin cambio» y «Borrar el dato» (ni la autorizada ni valores)
    assert v["sensibles"] == 1
    assert v["selects"] == [["sens_victima", ["", "-"], False]]
    assert "Sí" in v["valores"]
    p = [(x["m"], x["ruta"], x["c"]) for x in v["pedidos"]]
    assert p[0] == ("PATCH", "/api/personas/9", {"sensibles": {"victima": None}})
    # La anterior de otra ficha: unir o tomarla, en un solo diálogo
    assert "una anterior de OTRA PERSONA INVENTADA" in v["texto"] and "ficha 12" in v["texto"]
    assert v["botones"] == ["Cancelar", "Unir con esa ficha", "Es otra persona: tomarla"]
    assert v["desborde"] is False
    if movil == "1":
        assert all(h >= 44 for h in v["altos"])
    assert p[1] == ("PATCH", "/api/personas/9", {"cedula": "90000888", "base": {"cedula": None}})
    assert p[2] == ("POST", "/api/personas/9/fusionar", {"con_id": 12})
    assert p[3] == ("PATCH", "/api/personas/9", {"cedula": "90000888", "base": {"cedula": None}})
    assert p[4] == ("PATCH", "/api/personas/9", {"cedula": "90000888", "base": {"cedula": None}, "tomar_anterior": True})
    assert v["cedula"] == "90000888"
    assert len(p) == 5


def test_la_ayuda_de_ajustes_nombra_la_opcion_de_la_ficha():
    """La tarjeta legal de Ajustes manda a la salida de «Eliminar» que de verdad existe en la ficha."""
    ajustes = (WEB / "ajustes.js").read_text(encoding="utf-8")
    ficha = (WEB / "ficha.js").read_text(encoding="utf-8")
    assert "Suprimir datos" not in ajustes
    salida = "Suprimir por solicitud del titular (Ley 1581)"
    assert salida in ficha and f"«Eliminar → {salida}»" in ajustes
