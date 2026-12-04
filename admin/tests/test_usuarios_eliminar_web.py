"""Eliminar un usuario en Chromium (web/js/vistas/usuarios.js), contra el panel de verdad (uvicorn, en /panel como en
Railway): el administrador ve «Eliminar» en las acciones de la fila y en el detalle, con una sola confirmación corta;
desde la fila, el usuario sale de la lista; desde el detalle, vuelve a Usuarios. En el celular el botón mide 44 px o más
y no hay desborde horizontal. El coordinador no ve «Eliminar» (el servidor le responde 403). Sin errores de consola ni
violaciones de la CSP. Solo datos inventados. Se salta si no hay Node con Playwright, salvo en el CI."""
import json
import subprocess

import pytest

from conftest import CLAVE_USUARIO, crear_usuario
from test_agente_navegador import _servir, requiere_navegador

GUION = r"""const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const [base, usuario, clave, usuarioK, claveK, uidFila, uidDetalle, uidK] = process.argv.slice(2);
const espera = { timeout: 25000 };
const salida = { errores: [], csp: [] };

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
  const botones = (page, sel) => page.evaluate((s) => [...document.querySelectorAll(s)].map((b) => b.textContent.trim()), sel);

  // ── El administrador: desde la fila ──
  const a = await entrar(usuario, clave, { width: 1400, height: 900 });
  await a.page.goto(base + '/usuarios', { waitUntil: 'domcontentloaded' });
  await a.page.waitForSelector(`.tabla-usuarios tr[data-fila="${uidFila}"]`, espera);
  await a.page.click(`[data-acciones="${uidFila}"]`);
  await a.page.waitForSelector('dialog[open] [data-accion="eliminar"]', espera);
  salida.fila = { botones: await botones(a.page, 'dialog[open] [data-accion]'),
    clase: await a.page.getAttribute('dialog[open] [data-accion="eliminar"]', 'class') };
  await a.page.click('dialog[open] [data-accion="eliminar"]');
  await a.page.waitForSelector('dialog[open] [data-si]', espera);
  salida.fila.confirmacion = (await a.page.textContent('dialog[open] p')).trim();
  salida.fila.si = (await a.page.textContent('dialog[open] [data-si]')).trim();
  await a.page.click('dialog[open] [data-si]');
  await a.page.waitForFunction((uid) => !document.querySelector(`.tabla-usuarios tr[data-fila="${uid}"]`), uidFila, espera);
  salida.fila.aviso = await a.page.textContent('#avisos .aviso');
  salida.fila.sub = await a.page.textContent('.cabecera .sub');

  // ── Desde el detalle: vuelve a Usuarios ──
  await a.page.goto(base + '/usuarios/' + uidDetalle, { waitUntil: 'domcontentloaded' });
  await a.page.waitForSelector('.cabecera [data-accion="eliminar"]', espera);
  await a.page.click('.cabecera [data-accion="eliminar"]');
  await a.page.waitForSelector('dialog[open] [data-si]', espera);
  await a.page.click('dialog[open] [data-si]');
  await a.page.waitForFunction(() => location.pathname.endsWith('/usuarios'), null, espera);
  await a.page.waitForSelector('.tabla-usuarios tr[data-fila]', espera);
  salida.detalle = await a.page.evaluate(() => ({ ruta: location.pathname,
    filas: [...document.querySelectorAll('.tabla-usuarios tr[data-fila]')].map((tr) => tr.dataset.fila) }));
  salida.csp.push(...await a.page.evaluate(() => window.__csp));
  await a.ctx.close();

  // ── En el celular: el botón se toca bien y nada se desborda ──
  const m = await entrar(usuario, clave, { width: 390, height: 844 }, true);
  await m.page.goto(base + '/usuarios/' + uidK, { waitUntil: 'domcontentloaded' });
  await m.page.waitForSelector('.cabecera [data-accion="eliminar"]', espera);
  salida.movil = await m.page.evaluate(() => ({ alto: Math.round(document.querySelector('.cabecera [data-accion="eliminar"]').getBoundingClientRect().height),
    desborde: document.documentElement.scrollWidth - innerWidth }));
  salida.csp.push(...await m.page.evaluate(() => window.__csp));
  await m.ctx.close();

  // ── El coordinador: no lo ve, ni en la fila ni en el detalle ──
  const k = await entrar(usuarioK, claveK, { width: 1400, height: 900 });
  await k.page.goto(base + '/usuarios', { waitUntil: 'domcontentloaded' });
  await k.page.waitForSelector('.tabla-usuarios [data-acciones]', espera);
  const fila = await k.page.getAttribute('.tabla-usuarios [data-acciones]', 'data-acciones');
  await k.page.click(`[data-acciones="${fila}"]`);
  await k.page.waitForSelector('dialog[open] [data-accion]', espera);
  salida.coordinador = { fila: await botones(k.page, 'dialog[open] [data-accion]') };
  await k.page.keyboard.press('Escape');
  await k.page.goto(base + '/usuarios/' + fila, { waitUntil: 'domcontentloaded' });
  await k.page.waitForSelector('.cabecera [data-accion]', espera);
  salida.coordinador.detalle = await botones(k.page, '.cabecera [data-accion]');
  salida.csp.push(...await k.page.evaluate(() => window.__csp));
  await k.ctx.close();
  console.log(JSON.stringify(salida));
  await nav.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.fixture
def panel(cfg, tmp_path):
    with _servir(cfg, tmp_path) as servido:
        yield servido


@requiere_navegador
def test_el_administrador_elimina_usuarios_y_el_coordinador_no_ve_eliminar(panel, cfg, tmp_path):
    base, app, _, _ = panel
    db = app.state.db
    fila = crear_usuario(db, "planillero", usuario="pia.fila", nombre="Pía Fila Inventada")
    detalle = crear_usuario(db, "consultor", usuario="leo.detalle", nombre="Leo Detalle Inventado")
    queda = crear_usuario(db, "planillero", usuario="ana.queda", nombre="Ana Queda Inventada")
    k = crear_usuario(db, "planillero", usuario="kata.coord", nombre="Kata Coordinadora Inventada")
    db.usuarios.update_one({"_id": k["_id"]}, {"$set": {"rol": "coordinador"}})
    (tmp_path / "eliminar.cjs").write_text(GUION, encoding="utf-8")
    r = subprocess.run(["node", str(tmp_path / "eliminar.cjs"), base, cfg.usuario, cfg.clave, "kata.coord", CLAVE_USUARIO,
                        str(fila["_id"]), str(detalle["_id"]), str(k["_id"])], capture_output=True, text=True,
                       timeout=300)
    assert r.returncode == 0, (r.stdout[-3000:], r.stderr[-3000:])
    s = json.loads(r.stdout.strip().splitlines()[-1])
    assert s["errores"] == [] and s["csp"] == [], (s["errores"], s["csp"])

    # Desde la fila: el botón (peligro, al final), una confirmación corta y la fila sale de la lista
    f = s["fila"]
    assert f["botones"][-1] == "Eliminar" and "peligro" in f["clase"].split(), f
    assert f["confirmacion"] == ("¿Eliminar a pia.fila? Ya no podrá entrar. Lo que registró sigue a su nombre. "
                                 "No se puede deshacer."), f["confirmacion"]
    assert f["si"] == "Eliminar" and f["aviso"] == "Usuario eliminado"
    assert "no se borran" not in f["sub"]
    # Desde el detalle: vuelve a Usuarios, sin los eliminados
    d = s["detalle"]
    assert d["ruta"].endswith("/usuarios") and str(queda["_id"]) in d["filas"], d
    assert str(fila["_id"]) not in d["filas"] and str(detalle["_id"]) not in d["filas"], d
    assert {u["_id"] for u in db.usuarios.find({"eliminado": True})} == {fila["_id"], detalle["_id"]}
    # En el celular
    assert s["movil"]["alto"] >= 44 and s["movil"]["desborde"] <= 0, s["movil"]
    # El coordinador no lo ve
    c = s["coordinador"]
    assert c["fila"] and "Eliminar" not in c["fila"] and "Desactivar" in c["fila"], c
    assert c["detalle"] and "Eliminar" not in c["detalle"], c
