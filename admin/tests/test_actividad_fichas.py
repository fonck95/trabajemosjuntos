"""Registradas y modificadas (`cambio_tipo`, `cambio_desde`, `cambio_hasta`, `cambio_por` de `api/filtros.py`, y
`GET /api/personas/actividad`, `app/actividad.py`): lo que A y K ven en la barra de Habitantes y en el Panel.

* «Modificada» no cuenta el propio registro: ni la ficha recién creada ni lo que la auditoría anota en la misma
  petición del alta (la autorización, el acercamiento de la reunión).
* `cambio_por` atribuye como los indicadores de Usuarios: lo cargado de una planilla es de quien la capturó.
* Cada cifra del resumen es el total que la lista da con ese filtro (periodos, serie por día y por persona).
* `las_dos` es el total del periodo (el botón «Intervenidas»): las personas registradas o modificadas, cada una una
  vez (el total de la lista sin `cambio_tipo`), y es registradas + modificadas: la registrada en el periodo y luego
  modificada cuenta solo en «Registradas». El Excel de Habitantes con ese periodo trae a todas (también a quien marcó
  «No autorizó») y lo dice en la cabecera `X-Filas`.
* Las filas de A y K traen cuándo y quién registró y actualizó, y con el filtro puesto su último cambio en esas
  fechas; las de P, nada de eso.
Solo personas inventadas."""
from datetime import datetime, timedelta, timezone

import pytest

from app import actividad, modelo
from app.api import filtros as F
from conftest import insertar_personas

# El día se pregunta al usar, no al cargar el archivo: una corrida que cruza la medianoche de Colombia no mezcla dos días
def HOY():
    return modelo.hoy_local()


def DIA() -> str:
    return HOY().isoformat()


def AYER() -> str:
    return (HOY() - timedelta(days=1)).isoformat()


def ts(dia, hora: int = 10, minuto: int = 0) -> str:
    """Un instante de ese día de Colombia, como lo guarda el panel (UTC ISO)."""
    return datetime(dia.year, dia.month, dia.day, hora, minuto, tzinfo=modelo.ZONA).astimezone(timezone.utc).isoformat()


def _auditar(db, pid, accion, cuando, uid=0, usuario="admin", **extra):
    db.auditoria.insert_one({"ts": cuando, "usuario": usuario, "uid": uid, "rol": "admin", "accion": accion,
                             "entidad": "persona", "entidad_id": pid, **extra})


@pytest.fixture
def equipo(sesion, como):
    """Dos planilleros y unas fichas con su historia: nueva de hoy (de ana), nueva de hoy con la autorización del alta
    (de luis), vieja editada hoy por luis, vieja con un acercamiento de ana hoy, nueva de hoy editada después por luis,
    una de planilla que capturó ana y cargó el administrador, y una de ayer."""
    db = sesion.app.state.db
    ana, luis = como("planillero", usuario="ana.campo"), como("planillero", usuario="luis.rios")
    antes = HOY() - timedelta(days=20)
    ids = insertar_personas(db, [{"nombre": f"TEODORA INVENTADA {x}", "consentimiento": "si"} for x in
                                 ("NUEVA", "CON AUTORIZACION", "EDITADA", "ACERCADA", "NUEVA Y EDITADA", "PLANILLA", "AYER()")])
    nueva, con_aut, editada, acercada, nueva_editada, planilla, ayer = ids
    autor = lambda c: {"uid": c.uid, "usuario": c.usuario, "rol": "planillero"}  # noqa: E731
    fichas = {
        nueva: (ts(HOY(), 8), ts(HOY(), 8), autor(ana), None),
        con_aut: (ts(HOY(), 9), ts(HOY(), 9), autor(luis), None),
        editada: (ts(antes), ts(HOY(), 11), {"uid": 0, "usuario": "admin", "rol": "admin"}, autor(luis)),
        acercada: (ts(antes), ts(antes), {"uid": 0, "usuario": "admin", "rol": "admin"}, None),
        nueva_editada: (ts(HOY(), 8, 30), ts(HOY(), 15), autor(ana), autor(luis)),
        planilla: (ts(HOY(), 12), ts(HOY(), 12), {"uid": 0, "usuario": "admin", "rol": "admin", "capturado_por": ana.uid}, None),
        ayer: (ts(HOY() - timedelta(days=1), 16), ts(HOY() - timedelta(days=1), 16), autor(ana), None),
    }
    for pid, (creado, actualizado, creador, editor) in fichas.items():
        db.personas.update_one({"_id": pid}, {"$set": {
            "creado_en": creado, "actualizado_en": actualizado, "creado_por": creador,
            "actualizado_por": {**editor, "ts": actualizado} if editor else None}})
    _auditar(db, nueva, "crear", ts(HOY(), 8), ana.uid, ana.usuario)
    _auditar(db, con_aut, "crear", ts(HOY(), 9), luis.uid, luis.usuario)
    # La autorización del alta va en la misma petición: es parte del registro, no una modificación
    _auditar(db, con_aut, "autorizacion", ts(HOY(), 9), luis.uid, luis.usuario)
    _auditar(db, editada, "editar", ts(HOY(), 11), luis.uid, luis.usuario, campos=["telefono", "direccion"])
    _auditar(db, acercada, "acercamiento", ts(HOY(), 14), ana.uid, ana.usuario)
    _auditar(db, nueva_editada, "crear", ts(HOY(), 8, 30), ana.uid, ana.usuario)
    _auditar(db, nueva_editada, "editar", ts(HOY(), 15), luis.uid, luis.usuario, campos=["sexo"])
    _auditar(db, planilla, "crear", ts(HOY(), 12), 0, "admin", capturado_por=ana.uid)
    _auditar(db, ayer, "crear", ts(HOY() - timedelta(days=1), 16), ana.uid, ana.usuario)
    return {"ana": ana, "luis": luis, "nueva": nueva, "con_aut": con_aut, "editada": editada, "acercada": acercada,
            "nueva_editada": nueva_editada, "planilla": planilla, "ayer": ayer}


def _ids(c, **params):
    r = c.get("/api/personas", params={"q": "TEODORA", "por_pagina": 100, **params})
    assert r.status_code == 200, r.text
    return {f["id"] for f in r.json()["filas"]}


def test_modificadas_no_cuenta_el_propio_registro(sesion, equipo):
    e = equipo
    hoy = {"cambio_desde": DIA(), "cambio_hasta": DIA()}
    assert _ids(sesion, cambio_tipo="creado", **hoy) == {e["nueva"], e["con_aut"], e["nueva_editada"], e["planilla"]}
    # Ni la recién creada, ni la que solo tiene la autorización del alta, ni la creada hoy y editada horas después (esa
    # va en las registradas: nadie cuenta dos veces)
    assert _ids(sesion, cambio_tipo="actualizado", **hoy) == {e["editada"], e["acercada"]}
    # Para luis, que la editó y no la registró, sí es una modificada
    assert e["nueva_editada"] in _ids(sesion, cambio_tipo="actualizado", cambio_por=e["luis"].uid, **hoy)
    assert _ids(sesion, **hoy) == {e["nueva"], e["con_aut"], e["editada"], e["acercada"], e["nueva_editada"], e["planilla"]}
    assert _ids(sesion, cambio_tipo="creado", cambio_desde=AYER(), cambio_hasta=AYER()) == {e["ayer"]}


def test_el_margen_del_alta():
    alta = "2026-11-20T15:00:00+00:00"
    dentro = (F._instante(alta) + F.MARGEN_ALTA).isoformat()
    fuera = (F._instante(alta) + F.MARGEN_ALTA + timedelta(seconds=1)).isoformat()
    assert F._instante(dentro) - F._instante(alta) <= F.MARGEN_ALTA < F._instante(fuera) - F._instante(alta)
    assert F._instante("2026-11-20T15:00:00") == F._instante(alta)  # sin zona: UTC
    assert F._instante("ayer") is None and F._instante(None) is None


def test_por_persona_como_en_usuarios(sesion, equipo):
    e = equipo
    ana, luis = e["ana"].uid, e["luis"].uid
    hoy = {"cambio_desde": DIA(), "cambio_hasta": DIA()}
    # Lo de la planilla es de quien la capturó (ana), no del administrador que la cargó
    assert _ids(sesion, cambio_tipo="creado", cambio_por=ana, **hoy) == {e["nueva"], e["nueva_editada"], e["planilla"]}
    assert _ids(sesion, cambio_tipo="creado", cambio_por=0, **hoy) == set()
    assert _ids(sesion, cambio_tipo="creado", cambio_por=luis, **hoy) == {e["con_aut"]}
    # Modificó: sus entradas en la auditoría (ana, el acercamiento; luis, las dos ediciones)
    assert _ids(sesion, cambio_tipo="actualizado", cambio_por=ana, **hoy) == {e["acercada"]}
    assert _ids(sesion, cambio_tipo="actualizado", cambio_por=luis, **hoy) == {e["editada"], e["nueva_editada"]}
    assert _ids(sesion, cambio_por=luis, **hoy) == {e["con_aut"], e["editada"], e["nueva_editada"]}
    # Sin fechas: desde siempre
    assert _ids(sesion, cambio_tipo="creado", cambio_por=ana) == {e["nueva"], e["nueva_editada"], e["planilla"], e["ayer"]}


def test_sin_entrada_propia_cuenta_si_ya_existia(sesion, equipo):
    """Lo que cambia una importación no deja una entrada por persona: cuenta `actualizado_en`, si la ficha es de antes."""
    db = sesion.app.state.db
    (pid,) = insertar_personas(db, [{"nombre": "TEODORA INVENTADA IMPORTADA", "consentimiento": "si"}])
    db.personas.update_one({"_id": pid}, {"$set": {"creado_en": ts(HOY() - timedelta(days=9)), "actualizado_en": ts(HOY(), 7),
                                                    "actualizado_por": {"uid": 0, "usuario": "admin"}}})
    assert pid in _ids(sesion, cambio_tipo="actualizado", cambio_desde=DIA(), cambio_hasta=DIA())
    assert pid in _ids(sesion, cambio_tipo="actualizado", cambio_desde=DIA(), cambio_hasta=DIA(), cambio_por=0)
    assert pid not in _ids(sesion, cambio_tipo="actualizado", cambio_desde=DIA(), cambio_hasta=DIA(), cambio_por=equipo["ana"].uid)


def test_las_filas_dicen_quien_y_cuando_solo_a_a_y_k(sesion, como, equipo):
    e = equipo
    r = sesion.get("/api/personas", params={"q": "TEODORA", "cambio_desde": DIA(), "cambio_hasta": DIA(), "orden": "creado"})
    filas = {f["id"]: f for f in r.json()["filas"]}
    # Las registradas más recientes primero
    assert [f["id"] for f in r.json()["filas"]][:2] == [e["planilla"], e["con_aut"]]
    assert filas[e["nueva"]]["creado_por"] == "ana.campo" and filas[e["nueva"]]["creado_en"] == ts(HOY(), 8)
    assert filas[e["planilla"]]["creado_por"] == "ana.campo"  # quien la capturó
    assert filas[e["editada"]]["actualizado_por"] == "luis.rios"
    # Con el filtro, el último cambio de la fila en esas fechas (o None si solo se registró)
    assert filas[e["nueva"]]["cambio"] is None and filas[e["con_aut"]]["cambio"] is None
    c = filas[e["editada"]]["cambio"]
    assert c == {"ts": ts(HOY(), 11), "usuario": "luis.rios", "accion": "editar", "campos": ["telefono", "direccion"], "n": 1}
    assert filas[e["acercada"]]["cambio"]["accion"] == "acercamiento" and filas[e["acercada"]]["cambio"]["usuario"] == "ana.campo"
    # Sin el filtro, la fila no trae `cambio`
    sin = sesion.get("/api/personas", params={"q": "TEODORA"}).json()["filas"][0]
    assert "cambio" not in sin and "creado_en" in sin and "creado_por" in sin
    # El coordinador, como el administrador; el planillero no ve quién registró ni cuándo
    p = como("planillero").get("/api/personas", params={"q": "TEODORA"}).json()["filas"]
    assert p and not any(k in f for f in p for k in ("creado_en", "creado_por", "actualizado_en", "actualizado_por", "cambio"))


def test_el_cambio_de_la_fila_es_el_de_esa_persona_del_equipo(sesion, equipo):
    e = equipo
    r = sesion.get("/api/personas", params={"q": "TEODORA", "cambio_desde": DIA(), "cambio_hasta": DIA(),
                                            "cambio_por": e["luis"].uid})
    filas = {f["id"]: f for f in r.json()["filas"]}
    assert set(filas) == {e["con_aut"], e["editada"], e["nueva_editada"]}
    assert filas[e["nueva_editada"]]["cambio"]["campos"] == ["sexo"] and filas[e["con_aut"]]["cambio"] is None


def test_el_resumen_cuenta_lo_mismo_que_la_lista(sesion, equipo):
    e = equipo
    r = sesion.get("/api/personas/actividad")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["hoy"] == DIA() and [p["clave"] for p in a["periodos"]] == ["hoy", "ayer", "7d", "30d"]
    hoy = a["periodos"][0]
    assert (hoy["desde"], hoy["hasta"], hoy["registradas"], hoy["modificadas"]) == (DIA(), DIA(), 4, 2)
    assert a["periodos"][1]["registradas"] == 1 and a["periodos"][2]["registradas"] == 5
    assert len(a["serie"]) == actividad.DIAS_SERIE and a["serie"][-1] == {"dia": DIA(), "registradas": 4, "modificadas": 2}
    assert a["serie"][-2] == {"dia": AYER(), "registradas": 1, "modificadas": 0}

    def total(**params):
        return sesion.get("/api/personas", params={"por_pagina": 10, **params}).json()["total"]

    for p in a["periodos"]:
        assert p["registradas"] == total(cambio_tipo="creado", cambio_desde=p["desde"], cambio_hasta=p["hasta"]), p
        assert p["modificadas"] == total(cambio_tipo="actualizado", cambio_desde=p["desde"], cambio_hasta=p["hasta"]), p
    for s in a["serie"]:
        assert s["registradas"] == total(cambio_tipo="creado", cambio_desde=s["dia"], cambio_hasta=s["dia"]), s
        assert s["modificadas"] == total(cambio_tipo="actualizado", cambio_desde=s["dia"], cambio_hasta=s["dia"]), s
    d = a["detalle"]
    assert (d["desde"], d["hasta"], d["registradas"], d["modificadas"]) == (DIA(), DIA(), 4, 2)
    quien = {u["usuario"]: u for u in d["usuarios"]}
    assert set(quien) == {"ana.campo", "luis.rios"}
    assert (quien["ana.campo"]["registradas"], quien["ana.campo"]["modificadas"]) == (3, 1)
    assert (quien["luis.rios"]["registradas"], quien["luis.rios"]["modificadas"]) == (1, 2)
    assert quien["ana.campo"]["uid"] == e["ana"].uid and quien["ana.campo"]["rol"] == "planillero"
    for u in d["usuarios"]:
        assert u["registradas"] == total(cambio_tipo="creado", cambio_desde=DIA(), cambio_hasta=DIA(), cambio_por=u["uid"])
        assert u["modificadas"] == total(cambio_tipo="actualizado", cambio_desde=DIA(), cambio_hasta=DIA(), cambio_por=u["uid"])


def test_registradas_mas_modificadas_son_las_intervenidas(sesion, equipo):
    """«Registradas» + «Modificadas» = «Intervenidas» (`las_dos`, el total de la lista sin `cambio_tipo`): la ficha
    registrada en el periodo y luego modificada cuenta solo en «Registradas», así que nadie cuenta dos veces. Igual
    para cada persona del equipo."""
    e = equipo
    db = sesion.app.state.db
    hoy = {"cambio_desde": DIA(), "cambio_hasta": DIA()}
    registradas, modificadas = _ids(sesion, cambio_tipo="creado", **hoy), _ids(sesion, cambio_tipo="actualizado", **hoy)
    # Registrada a las 8:30 y editada a las 15:00: solo en «Registradas»
    assert e["nueva_editada"] in registradas and not registradas & modificadas
    assert _ids(sesion, **hoy) == registradas | modificadas and len(registradas | modificadas) == 6

    def total(**params):
        return sesion.get("/api/personas", params={"por_pagina": 10, **params}).json()["total"]

    a = sesion.get("/api/personas/actividad").json()
    h = a["periodos"][0]
    assert (h["registradas"], h["modificadas"], h["las_dos"]) == (4, 2, 6) and "en_ambas" not in h
    for p in [*a["periodos"], a["detalle"]]:
        assert p["las_dos"] == total(cambio_desde=p["desde"], cambio_hasta=p["hasta"]), p
        assert p["las_dos"] == p["registradas"] + p["modificadas"], p
    # «7 días»: la de ayer se suma a las registradas
    d7, d30 = a["periodos"][2], a["periodos"][3]
    assert (d7["registradas"], d7["modificadas"], d7["las_dos"]) == (5, 2, 7)
    # «30 días»: las dos viejas (de hace 20 días) también se registraron en el periodo, así que las que se modificaron
    # hoy ya están entre las siete registradas: 7 + 0 = 7
    assert (d30["registradas"], d30["modificadas"], d30["las_dos"]) == (7, 0, 7)
    assert a["detalle"]["las_dos"] == 6
    # Por persona del equipo: ana registró 3 y modificó otra; luis registró 1 y modificó 2 (una, la que registró ana:
    # para él es una modificada)
    quien = {u["usuario"]: u for u in a["detalle"]["usuarios"]}
    assert (quien["ana.campo"]["registradas"], quien["ana.campo"]["modificadas"], quien["ana.campo"]["las_dos"]) == (3, 1, 4)
    assert (quien["luis.rios"]["registradas"], quien["luis.rios"]["modificadas"], quien["luis.rios"]["las_dos"]) == (1, 2, 3)
    for u in a["detalle"]["usuarios"]:
        assert u["las_dos"] == total(cambio_por=u["uid"], **hoy) == u["registradas"] + u["modificadas"], u
    # El total del equipo no es la suma del de cada uno: a la «nueva y editada» la tocaron los dos
    assert sum(u["las_dos"] for u in a["detalle"]["usuarios"]) == 7 > a["detalle"]["las_dos"]
    # Quien registra y además modifica la misma ficha la lleva solo en sus registradas
    _auditar(db, e["nueva"], "editar", ts(HOY(), 17), e["ana"].uid, "ana.campo", campos=["telefono"])
    ana = next(u for u in sesion.get("/api/personas/actividad").json()["detalle"]["usuarios"] if u["usuario"] == "ana.campo")
    assert (ana["registradas"], ana["modificadas"], ana["las_dos"]) == (3, 1, 4)


def test_la_serie_por_dia_tampoco_cuenta_dos_veces(sesion, equipo):
    """En la serie del Panel, la ficha registrada y modificada el mismo día va solo en las registradas de ese día, como
    en la lista de ese día."""
    e = equipo
    db = sesion.app.state.db
    a = sesion.get("/api/personas/actividad").json()
    s = a["serie"][-1]
    h = a["periodos"][0]
    assert (s["registradas"], s["modificadas"]) == (h["registradas"], h["modificadas"]) == (4, 2)
    # `cuentas` prepara el filtro una sola vez y da lo mismo que contar cada tipo por separado (la consulta de la lista)
    for por in (None, e["ana"].uid, e["luis"].uid, 0):
        n = actividad.cuentas(db, DIA(), DIA(), por)
        assert {k: n[k] for k, _ in actividad.TIPOS} == {k: actividad.contar(db, t, DIA(), DIA(), por) for k, t in actividad.TIPOS}, por


def test_el_excel_de_habitantes_trae_todas_las_del_periodo(sesion, equipo):
    """El Excel de Habitantes con un periodo trae a todas las personas de la lista, también a quien marcó «No
    autorizó»: sus filas son el total de «Intervenidas» (`las_dos`) y lo dice la cabecera `X-Filas` (el aviso de la interfaz).
    Las tres exportaciones del panel (Habitantes, la base única y el mapa) piden incluirlas (`EXPORTAR_TODAS`)."""
    import io
    import json
    from pathlib import Path

    import openpyxl
    e = equipo
    db = sesion.app.state.db
    hoy = {"cambio_desde": DIA(), "cambio_hasta": DIA()}
    # Dos de las seis de hoy no autorizan: una que solo se registró y una que solo se modificó
    db.personas.update_many({"_id": {"$in": [e["nueva"], e["acercada"]]}}, {"$set": {"consentimiento": "no"}})
    d = sesion.get("/api/personas/actividad").json()["detalle"]
    assert (d["registradas"], d["modificadas"], d["las_dos"]) == (4, 2, 6)  # la barra las cuenta, como la lista
    assert sesion.get("/api/personas", params=hoy).json()["total"] == d["las_dos"]

    def exportar(**params):
        r = sesion.get("/api/exportar.xlsx", params={**hoy, "incluir_sin_autorizacion": 1, **params})
        assert r.status_code == 200, r.text
        filas = list(openpyxl.load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True))
        cab = list(filas[0])
        return r, {dict(zip(cab, x))["ID"] for x in filas[1:]}

    r, ids = exportar()
    assert ids == _ids(sesion, **hoy) and len(ids) == d["las_dos"] == 6
    assert r.headers["x-filas"] == "6" and "x-omitidas-sin-autorizacion" not in r.headers
    a = json.loads(db.auditoria.find_one({"accion": "exportar"}, sort=[("_id", -1)])["detalle"])
    assert a["filas"] == 6 and a["incluir_sin_autorizacion"] is True
    # Con un tipo, lo mismo: las registradas (4), también la que no autorizó
    r, ids = exportar(cambio_tipo="creado")
    assert ids == {e["con_aut"], e["nueva_editada"], e["planilla"], e["nueva"]} and r.headers["x-filas"] == "4"
    # Las tres exportaciones del panel mandan `incluir_sin_autorizacion=1`
    raiz = Path(__file__).resolve().parents[1]
    assert "export const EXPORTAR_TODAS = Object.freeze({ incluir_sin_autorizacion: 1 });" in (raiz / "web/js/ui.js").read_text(encoding="utf-8")
    for vista, llamada in (("personas.js", "descargar('/api/exportar.xlsx', { ...f, ...EXPORTAR_TODAS })"),
                           ("importar.js", "descargar('/api/exportar.xlsx', EXPORTAR_TODAS)"),
                           ("mapa.js", "descargar('/api/exportar.xlsx', { ...estado.filtros, ...zonaParams(), ...EXPORTAR_TODAS })")):
        assert llamada in (raiz / "web/js/vistas" / vista).read_text(encoding="utf-8"), vista



def test_el_aviso_de_la_exportacion_dice_las_filas():
    """El texto del aviso tras exportar (`textoExportacion` de web/js/ui.js) con lo que `descargar` (web/js/api.js) lee
    de la cabecera `X-Filas`; sin ella, el aviso de siempre."""
    import json
    import subprocess
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    api = (raiz / "web/js/api.js").read_text(encoding="utf-8")
    assert "entero('x-filas')" in api and "omitidas" not in api
    guion = ("import { readFileSync } from 'node:fs';\n"
             "const { textoExportacion } = await import('./web/js/ui.js');\n"
             "console.log(JSON.stringify(JSON.parse(readFileSync(0, 'utf8')).map((e) => textoExportacion(e))));")
    entradas = [{"filas": 798}, {"filas": 1}, {"filas": 1234}, {"nombre": "asistentes.csv", "filas": None}, None]
    r = subprocess.run(["node", "--input-type=module", "-e", guion], input=json.dumps(entradas), cwd=raiz,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-2000:]
    assert json.loads(r.stdout) == [
        "Excel con 798 personas (quedó registrada en la auditoría).",
        "Excel con 1 persona (quedó registrada en la auditoría).",
        "Excel con 1.234 personas (quedó registrada en la auditoría).",
        "Exportación lista (quedó registrada en la auditoría)",
        "Exportación lista (quedó registrada en la auditoría)"]


def test_el_resumen_de_otro_periodo_y_el_administrador(sesion, equipo):
    db = sesion.app.state.db
    # El administrador (uid 0, que no está en `usuarios`) edita la de ayer
    _auditar(db, equipo["ayer"], "editar", ts(HOY(), 16), 0, "admin", campos=["sexo"])
    a = sesion.get("/api/personas/actividad", params={"desde": AYER(), "hasta": DIA()}).json()
    d = a["detalle"]
    assert (d["desde"], d["hasta"], d["registradas"]) == (AYER(), DIA(), 5)
    admin = next(u for u in d["usuarios"] if u["uid"] == 0)
    assert admin["usuario"] == "admin" and admin["rol"] == "admin" and admin["modificadas"] == 1
    # De más a menos actividad
    assert [u["registradas"] + u["modificadas"] for u in d["usuarios"]] == sorted(
        (u["registradas"] + u["modificadas"] for u in d["usuarios"]), reverse=True)


def test_el_resumen_rechaza_fechas_malas(sesion):
    assert sesion.get("/api/personas/actividad", params={"desde": "01-12-2026"}).status_code == 422
    assert sesion.get("/api/personas/actividad", params={"desde": DIA(), "hasta": AYER()}).status_code == 422
    lejos = (HOY() - timedelta(days=actividad.MAX_DIAS)).isoformat()
    assert sesion.get("/api/personas/actividad", params={"desde": lejos, "hasta": DIA()}).status_code == 422
    # Una base vacía responde ceros
    a = sesion.get("/api/personas/actividad").json()
    assert a["detalle"]["usuarios"] == [] and all(p["registradas"] == p["modificadas"] == 0 for p in a["periodos"])


def test_el_resumen_y_el_filtro_son_de_a_y_k(sesion, como, equipo):
    for rol in ("planillero", "consultor"):
        c = como(rol)
        r = c.get("/api/personas/actividad")
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "permiso", (rol, r.text)
    p = como("planillero")
    assert p.get("/api/personas", params={"cambio_por": 0}).status_code == 403
    assert {"cambio_tipo", "cambio_desde", "cambio_hasta", "cambio_por"} <= set(F.VEDADOS)
    # «actividad» no se lee como el id de una ficha
    assert sesion.get("/api/personas/actividad").status_code == 200


def test_la_ficha_unida_lleva_el_cambio_y_la_suprimida_no_cuenta(sesion, equipo):
    db = sesion.app.state.db
    e = equipo
    (unida,) = insertar_personas(db, [{"nombre": "TEODORA INVENTADA UNIDA"}])
    db.personas.update_one({"_id": unida}, {"$set": {"fusionada_en": e["ayer"], "creado_en": ts(HOY() - timedelta(days=30))}})
    _auditar(db, unida, "editar", ts(HOY(), 13), e["ana"].uid, "ana.campo", campos=["correo"])
    ids = _ids(sesion, cambio_tipo="actualizado", cambio_desde=DIA(), cambio_hasta=DIA(), cambio_por=e["ana"].uid)
    assert e["ayer"] in ids and unida not in ids
    antes = sesion.get("/api/personas/actividad").json()["serie"][-1]["modificadas"]
    db.personas.update_one({"_id": e["editada"]}, {"$set": {"eliminado": True}})
    assert sesion.get("/api/personas/actividad").json()["serie"][-1]["modificadas"] == antes - 1


def test_exportar_las_de_una_persona_del_equipo(sesion, equipo):
    import io

    import openpyxl
    e = equipo
    r = sesion.get("/api/exportar.xlsx", params={"q": "TEODORA", "cambio_tipo": "creado", "cambio_desde": DIA(),
                                                 "cambio_hasta": DIA(), "cambio_por": e["ana"].uid})
    assert r.status_code == 200, r.text
    filas = list(openpyxl.load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True))
    cab = list(filas[0])
    assert {dict(zip(cab, x))["ID"] for x in filas[1:]} == {e["nueva"], e["nueva_editada"], e["planilla"]}
