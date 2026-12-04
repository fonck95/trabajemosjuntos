"""Catálogo de puestos de votación (1.4): semilla verificada (DIVIPOL presidencial 2026), reconocimiento desde la base
y API. Borrar un puesto con habitantes (pasarlos a otro o dejarlos sin puesto) y editarlo (el nombre nuevo llega a las
fichas; las mesas de menos se cuentan). Solo datos públicos del catálogo, puestos y personas inventados."""
import json

import pytest

from app import db as bd
from app import modelo
from app.api import ajustes as api_ajustes
from ayudas_g3 import coordinador
from conftest import insertar_personas


def test_semilla_verificada(bases):
    db = bases()
    datos = json.loads(bd.PUESTOS.read_text(encoding="utf-8"))
    assert datos["meta"]["eleccion"] == "2026-presidencial" and datos["meta"]["nombre_registraduria"] == "YONDO-CASABE"
    assert all(f["consultado"] == "2026-11-04" and f["url"].startswith("https://") for f in datos["meta"]["fuentes"])
    ps = list(db.puestos.find({"eleccion": "2026-presidencial"}).sort("codigo", 1))
    assert [p["codigo"] for p in ps] == ["00-01", "00-02", "99-25", "99-32", "99-50", "99-60", "99-65"]
    assert sum(p["mesas"] for p in ps) == 50 and sum(p["habilitados"]["total"] for p in ps) == 16121
    por = {p["codigo"]: p for p in ps}
    assert (por["00-01"]["mesas"], por["00-01"]["habilitados"]) == (35, {"mujeres": 5800, "hombres": 6364, "total": 12164})
    assert por["99-60"]["coord_dudosa"] is True and por["00-02"]["lat"] is None
    assert por["99-65"]["lat"] == 7.08815 and por["99-65"]["lon"] == -73.946147
    assert "EL PORVENIR" not in por["99-50"]["alias"]
    assert por["00-01"]["alias_ambiguos"] == ["CABECERA MUNICIPAL", "PUESTO CABECERA MUNICIPAL"]
    assert db.meta.find_one({"_id": "puestos_sembrados"})


def test_reconocer_contra_el_catalogo_sembrado(bases):
    db = bases()
    ps = bd.puestos_vigentes(db)
    ids = {p["codigo"]: p["_id"] for p in ps}
    assert modelo.reconocer_puesto("SAN MIGUEL DEL TIGRE", ps) == (ids["99-65"], False)
    assert modelo.reconocer_puesto("I.E.R. San Miguel del Tigre", ps) == (ids["99-65"], False)
    assert modelo.reconocer_puesto("CABECERA MUNICIPAL", ps) == (None, True)
    assert modelo.reconocer_puesto("LUIS", ps) == (None, False) and modelo.reconocer_puesto("SAN", ps) == (None, False)
    assert modelo.reconocer_puesto("C.E.R ALTO CIMITARRA", ps) == (ids["99-32"], False)
    assert modelo.reconocer_puesto("SAN FRANCISCO", ps) == (ids["99-32"], False)
    v = modelo.armar_votacion("COLISEO BENITO ARIAS", "Mesa # 5", ps, fuente="planilla", eleccion="2026-presidencial")
    assert v["puesto_id"] == ids["00-02"] and v["mesa"] is None and v["mesa_texto"] == "Mesa # 5"
    assert v["estado"] == "por_confirmar"  # el coliseo tiene 4 mesas
    v = modelo.armar_votacion(None, "Mesa # 9", ps, fuente="cedulas", eleccion=None, estado="por_confirmar")
    assert (v["puesto_id"], v["mesa"], v["mesa_texto"]) == (None, 9, "Mesa # 9")
    assert modelo.derivar_votacion(v) == {"puesto_votacion": None, "mesa": "Mesa # 9"}
    v = modelo.armar_votacion("ESCUELA DE OTRO PUEBLO", 3, ps, fuente="planilla", eleccion="x", municipio="PUERTO BERRIO")
    assert v["donde"] == "otro_municipio" and v["municipio"] == "PUERTO BERRIO" and v["puesto_texto"]
    assert modelo.armar_votacion(None, None, ps, fuente="planilla", eleccion="x") is None


def test_la_semilla_no_pisa_lo_editado_ni_se_repite(bases):
    db = bases()
    db.puestos.update_one({"codigo": "99-25"}, {"$set": {"nombre": "EDITADO A MANO", "editado": True}})
    db.puestos.delete_one({"codigo": "99-50"})
    bd.inicializar(db)
    assert db.puestos.find_one({"codigo": "99-25"})["nombre"] == "EDITADO A MANO"
    assert db.puestos.find_one({"codigo": "99-50"}) is None  # la semilla corre una sola vez


def test_api_de_puestos(sesion):
    c = sesion
    ps = c.get("/api/puestos").json()
    assert len(ps) == 7 and ps[0]["codigo"] == "00-01" and ps[0]["habilitados"]["total"] == 12164
    v0 = c.get("/api/ajustes").json()["catalogos_version"]
    r = c.post("/api/puestos", json={"eleccion": "2027-territoriales", "codigo": "00-01", "nombre": "Puesto inventado",
                                     "mesas": 3, "alias": ["inventado"], "lat": 7.0, "lon": -73.9,
                                     "habilitados": {"mujeres": 10, "hombres": 12}})
    assert r.status_code == 201, r.text
    nuevo = r.json()
    assert nuevo["nombre"] == "PUESTO INVENTADO" and nuevo["alias"] == ["INVENTADO"] and nuevo["habilitados"]["total"] == 22
    assert c.post("/api/puestos", json={"eleccion": "2027-territoriales", "codigo": "00-01", "nombre": "Otro",
                                        "mesas": 1}).status_code == 409
    assert c.post("/api/puestos", json={"codigo": "1-1", "nombre": "Malo", "mesas": 1}).status_code == 422
    assert c.post("/api/puestos", json={"codigo": "00-09", "nombre": "Sin lon", "mesas": 1, "lat": 7.0}).status_code == 422
    r = c.patch(f"/api/puestos/{nuevo['id']}", json={"mesas": 4, "activo": False})
    assert r.status_code == 200 and r.json()["mesas"] == 4 and r.json()["activo"] is False and r.json()["editado"]
    assert c.get("/api/puestos", params={"eleccion": "2027-territoriales"}).json() == []
    assert len(c.get("/api/puestos", params={"eleccion": "2027-territoriales", "todos": 1}).json()) == 1
    assert c.patch("/api/puestos/9999", json={"mesas": 2}).status_code == 404
    assert c.get("/api/ajustes").json()["catalogos_version"] == v0 + 2
    db = c.app.state.db
    assert db.auditoria.count_documents({"accion": {"$in": ["crear_puesto", "editar_puesto"]}}) == 2


def test_consultor_ve_codigo_y_nombre(cliente, como):
    c = como("consultor")
    ps = c.get("/api/puestos").json()
    assert ps and set(ps[0]) == {"id", "codigo", "nombre"}
    assert c.post("/api/puestos", json={"codigo": "00-09", "nombre": "No puede", "mesas": 1}).status_code == 403
    p = como("planillero")
    assert "mesas" in p.get("/api/puestos").json()[0]


@pytest.mark.parametrize("cuerpo", [{"codigo": "00-10", "nombre": "Ab", "mesas": 1},
                                     {"codigo": "00-10", "nombre": "Puesto", "mesas": 0},
                                     {"codigo": "00-10", "nombre": "Puesto", "mesas": 1, "area": "urbana"},
                                     {"codigo": "00-10", "nombre": "Puesto", "mesas": 1, "eleccion": "2027"},
                                     {"codigo": "00-10", "nombre": "Puesto", "mesas": 1, "lugar_id": 99999}])
def test_puesto_invalido(sesion, cuerpo):
    assert sesion.post("/api/puestos", json=cuerpo).status_code == 422


# ───────────────────────────── Borrar y editar con habitantes ─────────────────────────────

def _puesto_nuevo(c, codigo: str, nombre: str, mesas: int, **extra) -> int:
    r = c.post("/api/puestos", json={"codigo": codigo, "nombre": nombre, "mesas": mesas, **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _habitante(c, nombre: str, puesto_id: int, mesa: int) -> int:
    """Una persona inventada que vota en `puesto_id`, guardada como desde la ficha (PATCH del administrador)."""
    pid = insertar_personas(c.app.state.db, [{"nombre": nombre, "consentimiento": "pendiente"}])[0]
    r = c.patch(f"/api/personas/{pid}", json={"puesto_id": puesto_id, "mesa": mesa})
    assert r.status_code == 200, r.text
    return pid


def _auditoria(db, accion: str, entidad_id: int) -> dict:
    a = db.auditoria.find_one({"accion": accion, "entidad": "puesto", "entidad_id": entidad_id}, sort=[("_id", -1)])
    return json.loads(a["detalle"])


def test_borrar_puesto_sin_habitantes(sesion):
    c, db = sesion, sesion.app.state.db
    pid = _puesto_nuevo(c, "88-01", "Escuela inventada sin votantes", 2)
    v0 = c.get("/api/ajustes").json()["catalogos_version"]
    r = c.delete(f"/api/puestos/{pid}")
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "personas": 0, "reasignadas_a": None, "mesas_fuera_de_rango": 0}
    assert db.puestos.find_one({"_id": pid}) is None
    assert c.delete(f"/api/puestos/{pid}").status_code == 404
    assert c.get("/api/ajustes").json()["catalogos_version"] == v0 + 1
    assert _auditoria(db, "borrar_puesto", pid) == {"codigo": "88-01", "eleccion": "2026-presidencial", "personas": 0,
                                                    "reasignadas_a": None}


def test_borrar_puesto_con_habitantes_los_pasa_a_otro(sesion):
    c, db = sesion, sesion.app.state.db
    origen = _puesto_nuevo(c, "88-02", "Colegio inventado el origen", 30)
    destino = _puesto_nuevo(c, "88-03", "Escuela inventada el destino", 10)
    otra = _puesto_nuevo(c, "88-04", "Puesto inventado de otra eleccion", 5, eleccion="2027-territoriales")
    a = _habitante(c, "ANA INVENTADA MESA BAJA", origen, 3)
    b = _habitante(c, "BETO INVENTADO MESA ALTA", origen, 25)
    unida = _habitante(c, "CARLA INVENTADA UNIDA", origen, 4)
    db.personas.update_one({"_id": unida}, {"$set": {"fusionada_en": a}})
    # «Habitantes» en Ajustes: las fichas vigentes (la unida no cuenta)
    por = {p["id"]: p for p in c.get("/api/puestos", params={"todos": 1}).json()}
    assert (por[origen]["personas"], por[destino]["personas"]) == (2, 0)
    assert "personas" not in c.get("/api/puestos").json()[0]
    # Sin decir qué hacer con ellas: 409 con cuántas vigentes (la unida guarda la referencia, pero no se pregunta por ella)
    r = c.delete(f"/api/puestos/{origen}")
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["codigo"] == "puesto_con_personas" and d["personas"] == 2 and "Hay 2 habitantes" in d["mensaje"]
    # El destino tiene que ser otro puesto de la misma elección
    for malo in (origen, otra, 99999):
        assert c.delete(f"/api/puestos/{origen}", params={"reasignar_a": malo}).status_code == 422, malo
    assert db.puestos.find_one({"_id": origen}) and db.personas.count_documents({"votacion.puesto_id": origen}) == 3
    r = c.delete(f"/api/puestos/{origen}", params={"reasignar_a": destino})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "personas": 3, "reasignadas_a": destino, "mesas_fuera_de_rango": 1}
    assert db.puestos.find_one({"_id": origen}) is None and db.personas.count_documents({"votacion.puesto_id": origen}) == 0
    pa, pb = db.personas.find_one({"_id": a}), db.personas.find_one({"_id": b})
    for p in (pa, pb):
        assert p["votacion"]["puesto_id"] == destino and p["votacion"]["puesto_nombre"] == "ESCUELA INVENTADA EL DESTINO"
        assert p["puesto_votacion"] == "ESCUELA INVENTADA EL DESTINO"
    # La mesa 3 cabe en el destino; la 25 no: queda como texto y «por confirmar», como al escribirla fuera de rango
    assert (pa["votacion"]["mesa"], pa["mesa"], pa["votacion"]["estado"]) == (3, "3", "sin_verificar")
    assert (pb["votacion"]["mesa"], pb["votacion"]["mesa_texto"], pb["mesa"], pb["votacion"]["estado"]) == \
        (None, "25", "25", "por_confirmar")
    assert pb["completitud"] == bd.completitud(pb) and pb["completitud"] < pa["completitud"]
    assert c.get(f"/api/personas/{b}").json()["votacion"]["estado_efectivo"] == "por_confirmar"
    assert _auditoria(db, "borrar_puesto", origen) == {"codigo": "88-02", "eleccion": "2026-presidencial", "personas": 3,
                                                       "reasignadas_a": destino}


def test_borrar_puesto_dejandolos_sin_puesto(sesion):
    c, db = sesion, sesion.app.state.db
    origen = _puesto_nuevo(c, "88-05", "Caseta inventada la vieja", 4)
    a = _habitante(c, "DORA INVENTADA SIN PUESTO", origen, 2)
    antes = db.personas.find_one({"_id": a})["completitud"]
    r = c.delete(f"/api/puestos/{origen}", params={"soltar": 1})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "personas": 1, "reasignadas_a": None, "mesas_fuera_de_rango": 0}
    p = db.personas.find_one({"_id": a})
    v = p["votacion"]
    assert (v["puesto_id"], v["puesto_nombre"], v["puesto_texto"], v["estado"], v["mesa"]) == \
        (None, None, "CASETA INVENTADA LA VIEJA", "por_confirmar", 2)
    assert (p["puesto_votacion"], p["mesa"]) == ("CASETA INVENTADA LA VIEJA", "2")
    # Con el nombre como texto sigue teniendo puesto, a medias (no es del catálogo)
    assert modelo.tiene_dato(p, "puesto") and p["completitud"] == bd.completitud(p) < antes
    assert _auditoria(db, "borrar_puesto", origen)["personas"] == 1


def test_no_se_borra_el_unico_puesto_de_la_eleccion_vigente(sesion):
    c, db = sesion, sesion.app.state.db
    uno = db.puestos.find_one({"codigo": "00-01", "eleccion": "2026-presidencial"})["_id"]
    db.puestos.delete_many({"eleccion": "2026-presidencial", "_id": {"$ne": uno}})
    r = c.delete(f"/api/puestos/{uno}", params={"soltar": 1})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "unico_puesto"
    assert db.puestos.find_one({"_id": uno})
    # El único de otra elección sí se borra
    otra = _puesto_nuevo(c, "88-07", "Puesto inventado solitario", 3, eleccion="2027-territoriales")
    assert c.delete(f"/api/puestos/{otra}").status_code == 200


def test_borrar_puesto_con_solo_fichas_unidas_o_suprimidas_no_pregunta(sesion):
    """Las fichas que ya no están vigentes (unidas o suprimidas) no cuentan como habitantes: el borrado sin `soltar` no
    responde 409 y las suelta (el nombre queda escrito, «por confirmar»)."""
    c, db = sesion, sesion.app.state.db
    origen = _puesto_nuevo(c, "88-15", "Caseta inventada de fichas viejas", 4)
    otra = _habitante(c, "HUGO INVENTADO VIGENTE", db.puestos.find_one({"codigo": "99-65"})["_id"], 1)
    unida = _habitante(c, "IRMA INVENTADA UNIDA", origen, 1)
    suprimida = _habitante(c, "JULIO INVENTADO SUPRIMIDO", origen, 2)
    db.personas.update_one({"_id": unida}, {"$set": {"fusionada_en": otra}})
    db.personas.update_one({"_id": suprimida}, {"$set": {"eliminado": True}})
    assert {p["id"]: p for p in c.get("/api/puestos", params={"todos": 1}).json()}[origen]["personas"] == 0
    r = c.delete(f"/api/puestos/{origen}")
    assert r.status_code == 200, r.text
    assert r.json()["personas"] == 2 and db.puestos.find_one({"_id": origen}) is None
    for x in (unida, suprimida):
        v = db.personas.find_one({"_id": x})["votacion"]
        assert (v["puesto_id"], v["puesto_texto"], v["estado"]) == (None, "CASETA INVENTADA DE FICHAS VIEJAS", "por_confirmar")


def test_el_ultimo_puesto_activo_de_la_eleccion_vigente_no_se_borra_ni_se_apaga(sesion):
    """Los inactivos no cuentan: con el resto inactivo, X no se borra (ni pasando sus fichas a uno inactivo), no se
    desactiva y no se pasa a otra elección. Los inactivos sí se borran, y X también cuando hay otro activo."""
    c, db = sesion, sesion.app.state.db
    x = db.puestos.find_one({"codigo": "00-01", "eleccion": "2026-presidencial"})["_id"]
    y = db.puestos.find_one({"codigo": "00-02", "eleccion": "2026-presidencial"})["_id"]
    z = db.puestos.find_one({"codigo": "99-25", "eleccion": "2026-presidencial"})["_id"]
    db.puestos.update_many({"eleccion": "2026-presidencial", "_id": {"$ne": x}}, {"$set": {"activo": False}})
    for params in ({"soltar": 1}, {"reasignar_a": y}):
        r = c.delete(f"/api/puestos/{x}", params=params)
        assert r.status_code == 409 and r.json()["detail"]["codigo"] == "unico_puesto", params
        assert "único puesto activo" in r.json()["detail"]["mensaje"]
    for cuerpo in ({"activo": False}, {"eleccion": "2027-territoriales"}):
        r = c.patch(f"/api/puestos/{x}", json=cuerpo)
        assert r.status_code == 409 and r.json()["detail"]["codigo"] == "unico_puesto", cuerpo
    p = db.puestos.find_one({"_id": x})
    assert (p["activo"], p["eleccion"], p.get("borrando")) == (True, "2026-presidencial", None)
    assert bd.puestos_vigentes(db) == [p]
    # Los demás datos del último activo sí se editan; un inactivo se borra o se pasa a otra elección
    assert c.patch(f"/api/puestos/{x}", json={"mesas": 36}).status_code == 200
    assert c.delete(f"/api/puestos/{z}", params={"soltar": 1}).status_code == 200
    assert c.patch(f"/api/puestos/{y}", json={"activo": True}).status_code == 200
    # Con otro activo, X ya se desactiva y se borra
    assert c.patch(f"/api/puestos/{x}", json={"activo": False}).status_code == 200
    assert c.delete(f"/api/puestos/{x}", params={"soltar": 1}).status_code == 200
    assert [q["_id"] for q in bd.puestos_vigentes(db)] == [y]


def test_un_puesto_que_se_esta_borrando_no_se_elige_y_no_se_borra_durante_una_importacion(sesion):
    """Mientras se borra, el puesto está marcado (`borrando`, inactivo): la ficha no lo elige, el texto no lo reconoce
    y no sirve de destino. Con una importación en curso (usa el catálogo que leyó al empezar) no se borra ninguno."""
    c, db = sesion, sesion.app.state.db
    x = _puesto_nuevo(c, "88-16", "Salon inventado que se borra", 4)
    y = _puesto_nuevo(c, "88-17", "Coliseo inventado que se queda", 4)
    pid = _habitante(c, "KAREN INVENTADA DEL COLISEO", y, 1)
    db.puestos.update_one({"_id": x}, {"$set": {"activo": False, "borrando": True}})
    r = c.patch(f"/api/personas/{pid}", json={"puesto_id": x, "donde": "yondo", "mesa": "2"})
    assert r.status_code == 422 and r.json()["detail"] == "El puesto no existe"
    v = c.patch(f"/api/personas/{pid}", json={"puesto_texto": "Salon inventado que se borra"}).json()["votacion"]
    assert (v["puesto_id"], v["puesto_texto"]) == (None, "Salon inventado que se borra")
    r = c.delete(f"/api/puestos/{y}", params={"reasignar_a": x})
    assert r.status_code == 422 and db.puestos.find_one({"_id": y})
    # Una importación tiene el turno: 409, y el puesto queda como estaba
    assert c.patch(f"/api/personas/{pid}", json={"puesto_id": y, "mesa": "1"}).status_code == 200
    assert bd.tomar_turno(db, "importando", "otra-importacion", 5)
    r = c.delete(f"/api/puestos/{y}", params={"soltar": 1})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "importando"
    py = db.puestos.find_one({"_id": y})
    assert py["activo"] is True and "borrando" not in py
    assert db.personas.find_one({"_id": pid})["votacion"]["puesto_id"] == y
    bd.soltar_turno(db, "importando", "otra-importacion")
    assert c.delete(f"/api/puestos/{y}", params={"soltar": 1}).status_code == 200
    assert db.personas.find_one({"_id": pid})["votacion"]["puesto_id"] is None


def test_dos_borrados_a_la_vez_se_ven_por_la_marca(sesion, monkeypatch):
    """Otro borrado que corre a la vez (aquí: marca su puesto justo antes de que este tome el turno). Con la marca
    puesta se vuelve a mirar: si el destino se está borrando, o si ya no queda otro puesto activo, se quita la marca,
    no se borra nada y las fichas no se mueven."""
    c, db = sesion, sesion.app.state.db
    x = db.puestos.find_one({"codigo": "00-01", "eleccion": "2026-presidencial"})["_id"]
    y = db.puestos.find_one({"codigo": "00-02", "eleccion": "2026-presidencial"})["_id"]
    pid = _habitante(c, "LIDIA INVENTADA DEL CRUCE", x, 2)
    tomar = bd.tomar_turno

    def otro_borrado(db_, nombre, dueño, minutos):
        db_.puestos.update_one({"_id": y}, {"$set": {"activo": False, "borrando": True}})
        return tomar(db_, nombre, dueño, minutos)

    monkeypatch.setattr(api_ajustes.bd, "tomar_turno", otro_borrado)
    # X → Y mientras Y se borra: 422
    r = c.delete(f"/api/puestos/{x}", params={"reasignar_a": y})
    assert r.status_code == 422, r.text
    px = db.puestos.find_one({"_id": x})
    assert px["activo"] is True and "borrando" not in px
    assert db.personas.find_one({"_id": pid})["votacion"]["puesto_id"] == x
    # Los dos últimos activos a la vez: el que mira después ve que no queda otro y no borra
    db.puestos.update_many({"eleccion": "2026-presidencial", "_id": {"$nin": [x, y]}}, {"$set": {"activo": False}})
    db.puestos.update_one({"_id": y}, {"$set": {"activo": True}, "$unset": {"borrando": ""}})
    r = c.delete(f"/api/puestos/{x}", params={"soltar": 1})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "unico_puesto"
    px = db.puestos.find_one({"_id": x})
    assert px["activo"] is True and "borrando" not in px
    assert db.personas.find_one({"_id": pid})["votacion"]["puesto_id"] == x


def test_la_votacion_con_un_puesto_de_otra_eleccion_no_pasa_a_la_vigente(sesion, como):
    """La ficha muestra elegido, «(fuera del catálogo)», el puesto de otra elección. Guardar la mesa (con ese puesto, o
    sola) no le pone la elección vigente: conserva la del puesto y queda «por confirmar», para A, K y P. Con un puesto
    del catálogo vigente pasa a la vigente."""
    c, db = sesion, sesion.app.state.db
    viejo = _puesto_nuevo(c, "88-18", "Escuela inventada de antes", 8, eleccion="2022-congreso")
    nuevo = _puesto_nuevo(c, "88-19", "Escuela inventada de ahora", 8)
    pv = db.puestos.find_one({"_id": viejo})
    k = coordinador(c.app, db)
    p = como("planillero")
    try:
        casos = ((c, {"puesto_id": viejo, "donde": "yondo", "mesa": "2", "mesa_libre": True}),
                 (k, {"mesa": "3"}), (p, {"puesto_id": viejo, "donde": "yondo", "mesa": "4"}),
                 (c, {"votacion_verificada": True}))
        for i, (quien, cuerpo) in enumerate(casos):
            pid = insertar_personas(db, [{"nombre": f"MATEO INVENTADO DE ANTES {i}", "consentimiento": "pendiente"}])[0]
            v = {"puesto_id": viejo, "puesto_nombre": pv["nombre"], "puesto_texto": None, "mesa": 1, "mesa_texto": None,
                 "donde": "yondo", "municipio": None, "eleccion": "2022-congreso", "estado": "verificado",
                 "fuente": "titular"}
            db.personas.update_one({"_id": pid}, {"$set": {"votacion": v, **modelo.derivar_votacion(v)}})
            assert c.get(f"/api/personas/{pid}").json()["votacion"]["estado_efectivo"] == "por_confirmar"
            r = quien.patch(f"/api/personas/{pid}", json=cuerpo)
            assert r.status_code == 200, (i, r.text)
            g = db.personas.find_one({"_id": pid})["votacion"]
            assert (g["puesto_id"], g["eleccion"], g["estado"]) == (viejo, "2022-congreso", "por_confirmar"), i
            assert c.get(f"/api/personas/{pid}").json()["votacion"]["estado_efectivo"] == "por_confirmar"
        r = c.patch(f"/api/personas/{pid}", json={"puesto_id": nuevo, "donde": "yondo", "mesa": "2"})
        g = r.json()["votacion"]
        assert (g["puesto_id"], g["eleccion"], g["estado"], g["estado_efectivo"]) == \
            (nuevo, "2026-presidencial", "sin_verificar", "sin_verificar")
    finally:
        k.close()


def test_borrar_puesto_solo_quien_gestiona_los_puestos(sesion, como):
    c, db = sesion, sesion.app.state.db
    pid = _puesto_nuevo(c, "88-08", "Escuela inventada protegida", 3)
    for rol in ("planillero", "consultor"):
        x = como(rol)
        r = x.delete(f"/api/puestos/{pid}", params={"soltar": 1})
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "permiso", rol
        assert all("personas" not in p for p in x.get("/api/puestos", params={"todos": 1}).json())
    assert db.puestos.find_one({"_id": pid})
    k = coordinador(c.app, db)
    try:
        assert "personas" in k.get("/api/puestos", params={"todos": 1}).json()[0]
        assert k.delete(f"/api/puestos/{pid}").status_code == 200
    finally:
        k.close()
    assert db.puestos.find_one({"_id": pid}) is None


def test_editar_puesto_lleva_el_nombre_a_las_fichas_y_cuenta_las_mesas_fuera(sesion):
    c, db = sesion, sesion.app.state.db
    pid = _puesto_nuevo(c, "88-09", "Escuela inventada nombre viejo", 20)
    otro = db.puestos.find_one({"codigo": "99-65"})["_id"]
    a = _habitante(c, "ELENA INVENTADA MESA CINCO", pid, 5)
    b = _habitante(c, "FABIO INVENTADO MESA DIECIOCHO", pid, 18)
    ajena = _habitante(c, "GLORIA INVENTADA DE OTRO PUESTO", otro, 1)
    nombre_ajeno = db.personas.find_one({"_id": ajena})["puesto_votacion"]
    r = c.patch(f"/api/puestos/{pid}", json={"nombre": "Escuela inventada nombre nuevo"})
    assert r.status_code == 200 and r.json()["nombre"] == "ESCUELA INVENTADA NOMBRE NUEVO"
    assert "mesas_fuera_de_rango" not in r.json()
    for x in (a, b):
        p = db.personas.find_one({"_id": x})
        assert p["votacion"]["puesto_nombre"] == p["puesto_votacion"] == "ESCUELA INVENTADA NOMBRE NUEVO"
    assert c.get(f"/api/personas/{a}").json()["puesto_votacion"] == "ESCUELA INVENTADA NOMBRE NUEVO"
    assert db.personas.find_one({"_id": ajena})["puesto_votacion"] == nombre_ajeno
    assert _auditoria(db, "editar_puesto", pid) == {"campos": ["nombre"], "personas": 2}
    # Bajar las mesas dice cuántas quedaron por encima, sin cambiarlas
    r = c.patch(f"/api/puestos/{pid}", json={"mesas": 10})
    assert r.status_code == 200 and r.json()["mesas"] == 10 and r.json()["mesas_fuera_de_rango"] == 1
    assert db.personas.find_one({"_id": b})["votacion"]["mesa"] == 18
    assert c.patch(f"/api/puestos/{pid}", json={"mesas": 20}).json()["mesas_fuera_de_rango"] == 0
    # El código también se cambia (y choca con uno que ya está)
    r = c.patch(f"/api/puestos/{pid}", json={"codigo": "88-19"})
    assert r.status_code == 200 and (r.json()["codigo"], r.json()["zona"]) == ("88-19", "88")
    assert c.patch(f"/api/puestos/{pid}", json={"codigo": "99-65"}).status_code == 409
