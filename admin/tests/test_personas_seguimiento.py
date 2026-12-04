"""Seguimiento y datos nuevos de la ficha (1.3, 1.4, 1.7, 2.4, 8.2): situación, «no disponible», «marcar como
atendido», duplicado, avisos de coherencia, datos sensibles sin autorización por categoría, votación desde el panel,
alta con autorización y alta simultánea. Solo datos inventados."""
import json

from app import modelo
from ayudas_g3 import coordinador, persona, puesto


def test_situacion_no_disponible_y_atendido(sesion, como):
    db = sesion.app.state.db
    pid = persona(db, nombre="ADELAIDA INVENTADA SEGUIMIENTO", tipo_documento="CC")
    p = como("planillero")
    f = p.post(f"/api/personas/{pid}/situacion", json={"estado": "no_reside"}).json()
    assert f["situacion"]["estado"] == "no_reside" and f["situacion"]["confirmada"] is False
    assert p.post(f"/api/personas/{pid}/situacion", json={"estado": "activa"}).status_code == 403
    assert p.post(f"/api/personas/{pid}/situacion", json={"estado": "no_reside", "confirmar": True}).status_code == 403
    f = sesion.post(f"/api/personas/{pid}/situacion", json={"estado": "activa"}).json()
    assert f["situacion"]["estado"] == "activa" and f["situacion"]["confirmada"] is True
    a = db.auditoria.find_one({"accion": "situacion", "entidad_id": pid, "uid": p.uid})
    assert a["estado"] == "no_reside"
    # «No lo tiene»: sale de faltan; C solo cédula, puesto y mesa
    assert "cedula" in p.get(f"/api/personas/{pid}").json()["faltan"]
    f = p.post(f"/api/personas/{pid}/no-disponible", json={"campo": "cedula", "motivo": "no_tiene"}).json()
    assert "cedula" not in f["faltan"] and f["no_disponible"]["cedula"]["motivo"] == "no_tiene"
    f = p.post(f"/api/personas/{pid}/no-disponible", json={"campo": "cedula", "quitar": True}).json()
    assert "cedula" in f["faltan"]
    assert como("consultor").post(f"/api/personas/{pid}/no-disponible",
                                  json={"campo": "telefono", "motivo": "no_tiene"}).status_code == 403
    # «Marcar como atendido» es la única vía que borra el pendiente
    db.personas.update_one({"_id": pid}, {"$set": {"requiere_actualizacion": {"motivo": "pedido_consultor", "uid": 9,
                                                                              "usuario": "c", "ts": "x", "nota": "Dirección"}}})
    assert p.patch(f"/api/personas/{pid}", json={"ocupacion": "Docente"}).json()["requiere_actualizacion"]
    f = p.post(f"/api/personas/{pid}/actualizacion", json={"nota": "Se actualizó la dirección"}).json()
    assert f["requiere_actualizacion"] is None
    assert db.auditoria.find_one({"accion": "actualizacion_atendida", "entidad_id": pid, "uid": p.uid})
    assert p.post(f"/api/personas/{pid}/actualizacion", json={"pedir": True}).status_code == 403
    f = sesion.post(f"/api/personas/{pid}/actualizacion", json={"pedir": True, "nota": "Revisar"}).json()
    assert f["requiere_actualizacion"]["motivo"] == "administrador"


def test_duplicado_y_avisos(sesion, como):
    db = sesion.app.state.db
    a = persona(db, nombre="BALBINA INVENTADA DUPLICADA")
    b = persona(db, nombre="BALBINA INVENTADA DUPLICADA BIS")
    p = como("planillero")
    r = p.post(f"/api/personas/{a}/duplicado", json={"con_id": b, "nota": "Es la misma"})
    assert r.status_code == 200
    c = db.coincidencias.find_one({"_id": r.json()["id"]})
    assert c["motivo"] == "reporte" and {c["persona_id"], c["candidato_id"]} == {a, b}
    assert p.post(f"/api/personas/{b}/duplicado", json={"con_id": a}).json()["id"] == c["_id"]  # no se repite
    assert p.post(f"/api/personas/{a}/duplicado", json={"con_id": a}).status_code == 404
    hoy = modelo.hoy_local()
    f = sesion.patch(f"/api/personas/{a}", json={"edad": 20, "fecha_nacimiento": f"{hoy.year - 40}-01-01",
                                                 "tipo_documento": "TI", "cedula": "1001234567"}).json()
    assert any("no coincide" in x for x in f["avisos"]) and any("tarjeta de identidad" in x for x in f["avisos"])
    assert f["edad_efectiva"] == 40 and f["rango_edad"] == "35-44"  # manda la fecha
    assert p.patch(f"/api/personas/{b}", json={"estado_civil": "Inventado"}).status_code == 422
    f = p.patch(f"/api/personas/{b}", json={"estado_civil": "Viudo(a)", "estrato": 2, "jefe_hogar": True}).json()
    assert (f["estado_civil"], f["estrato"], f["jefe_hogar"]) == ("Viudo(a)", 2, True)


def test_sensibles_sin_autorizacion_por_categoria(sesion, como):
    """Todas las personas autorizaron el tratamiento de sus datos: con los sensibles activos, P registra cualquier
    categoría sin una autorización por categoría (antes: 422 «no autorizó»). Apagados, nada. Ni la ficha ni la
    auditoría llevan los valores."""
    db = sesion.app.state.db
    pid = persona(db, nombre="CALIXTA INVENTADA SENSIBLE", tipo_documento="CC")
    p = como("planillero")
    r = p.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal"}})
    assert r.status_code == 422 and "desactivados" in r.json()["detail"]  # apagados
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    assert not db.personas.find_one({"_id": pid}).get("sensibles_autorizados")  # ninguna categoría autorizada
    r = p.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal", "victima": "Sí"}})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["sensibles_registrados"] == ["etnia", "victima"] and "sensibles" not in f
    assert db.personas.find_one({"_id": pid})["sensibles"] == {"etnia": "Raizal", "victima": "Sí"}
    auditoria = json.dumps(list(db.auditoria.find({"entidad_id": pid}, {"_id": 0})), default=str, ensure_ascii=False)
    assert "Raizal" not in auditoria and db.auditoria.find_one({"accion": "editar", "entidad_id": pid, "uid": p.uid})
    # Un valor fuera del catálogo o una categoría desconocida siguen siendo 422
    assert p.patch(f"/api/personas/{pid}", json={"sensibles": {"discapacidad": "Inventada"}}).status_code == 422
    assert p.patch(f"/api/personas/{pid}", json={"sensibles": {"religion": "Inventada"}}).status_code == 422
    # P cambia un valor, pero no lo vacía (como en los demás campos): borrar es de A y K
    assert p.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Rrom"}}).status_code == 200
    r = p.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": None}})
    assert r.status_code == 422 and "vaciar" in r.json()["detail"]
    assert db.personas.find_one({"_id": pid})["sensibles"] == {"etnia": "Rrom", "victima": "Sí"}
    # Apagados otra vez: P no registra nada
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": False}})
    r = p.patch(f"/api/personas/{pid}", json={"sensibles": {"discapacidad": "Visual"}})
    assert r.status_code == 422 and "desactivados" in r.json()["detail"]
    assert "discapacidad" not in db.personas.find_one({"_id": pid})["sensibles"]


def test_sensibles_lo_demas_de_p_y_c_sigue_igual(sesion, como):
    """Sin la autorización por categoría, P y C no ganan nada más: C no edita (403), ninguno de los dos lee los valores
    (403) y sus fichas no los traen."""
    db = sesion.app.state.db
    pid = persona(db, nombre="DIONISIA INVENTADA SENSIBLE", tipo_documento="CC", consentimiento="si",
                  sensibles={"victima": "Sí"})
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    p, c = como("planillero"), como("consultor")
    assert c.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal"}}).status_code == 403
    for quien in (p, c):
        assert quien.get(f"/api/personas/{pid}/sensibles").status_code == 403
    assert "sensibles" not in p.get(f"/api/personas/{pid}").json()
    assert db.personas.find_one({"_id": pid})["sensibles"] == {"victima": "Sí"}
    assert not db.auditoria.find_one({"accion": "ver_sensibles", "entidad_id": pid})


def test_votacion_desde_el_panel(sesion, como):
    db = sesion.app.state.db
    puesto(db, 903, "ESCUELA INVENTADA LAS GARZAS", "T-03", mesas=5)
    puesto(db, 904, "COLISEO INVENTADO EL NARANJO", "T-04", mesas=4)
    pid = persona(db, nombre="DIGNA INVENTADA VOTA")
    p = como("planillero")
    f = p.patch(f"/api/personas/{pid}", json={"puesto_texto": "inventada las garzas", "mesa": "Mesa # 2"}).json()
    v = f["votacion"]
    assert (v["puesto_id"], v["mesa"], v["mesa_texto"], v["fuente"], v["estado"]) == (903, 2, "Mesa # 2", "panel", "sin_verificar")
    assert f["puesto_votacion"] == "ESCUELA INVENTADA LAS GARZAS" and f["mesa"] == "Mesa # 2"
    assert v["eleccion"] == "2026-presidencial" and v["estado_efectivo"] == "sin_verificar"
    # P: una mesa fuera de rango no se guarda como número y queda por confirmar; el anterior va a alternos
    f = p.patch(f"/api/personas/{pid}", json={"puesto_id": 904, "mesa": 9}).json()
    assert f["votacion"]["mesa"] is None and f["votacion"]["estado"] == "por_confirmar" and f["votacion"]["mesa_texto"] == "9"
    assert any(a["campo"] == "votacion" and a["valor"]["puesto_id"] == 903 for a in f["alternos"])
    # A (y K), a mano (`mesa_libre`, lo manda su formulario), sí guardan la mesa que digan como número, de 1 a 999,
    # aunque el puesto tenga menos (el catálogo puede no estar al día): no queda por confirmar. Más de 999 sí
    f = sesion.patch(f"/api/personas/{pid}", json={"mesa": 9, "mesa_libre": True}).json()
    assert (f["votacion"]["puesto_id"], f["votacion"]["mesa"], f["votacion"]["estado"]) == (904, 9, "sin_verificar")
    f = sesion.patch(f"/api/personas/{pid}", json={"mesa": 1000, "mesa_libre": True}).json()
    assert f["votacion"]["mesa"] is None and f["votacion"]["estado"] == "por_confirmar"
    # Sin la marca (el asistente, las planillas por foto: lo que lee el modelo) rige el tope del puesto, también con la
    # sesión de A o K; P no gana nada con la marca
    k = coordinador(sesion.app, db)
    try:
        for quien, cuerpo in ((sesion, {"mesa": 8}), (k, {"puesto_texto": "Coliseo inventado el Naranjo", "mesa": "111"}),
                              (p, {"mesa": 7, "mesa_libre": True})):
            v = quien.patch(f"/api/personas/{pid}", json=cuerpo).json()["votacion"]
            assert (v["puesto_id"], v["mesa"], v["mesa_texto"], v["estado"]) == \
                (904, None, str(cuerpo["mesa"]), "por_confirmar"), cuerpo
    finally:
        k.close()
    # P no vacía el puesto; verificado con el titular
    assert p.patch(f"/api/personas/{pid}", json={"puesto_id": None}).status_code == 422
    f = p.patch(f"/api/personas/{pid}", json={"mesa": 3, "votacion_verificada": True}).json()
    assert f["votacion"]["estado"] == "verificado" and f["votacion"]["fuente"] == "titular"
    assert db.personas.find_one({"_id": pid})["avance"].get("puesto")


def test_alta_con_autorizacion_y_alta_simultanea(sesion, como):
    db = sesion.app.state.db
    p, q = como("planillero"), como("planillero")
    r = p.post("/api/personas", json={"nombre": "Eufemia Inventada Nueva", "telefono": "3017778899", "forzar": True,
                                      "sexo": "F", "edad": 40, "autorizacion": {
                                          "estado": "si", "medio": "verbal_presencial", "canales": ["llamada", "visita"],
                                          "evidencia": "En su casa, 4 nov", "mayor_declarado": True}})
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["consentimiento"] == "si" and f["contacto_habilitado"] is True and f["consentimiento_canales"] == ["llamada", "visita"]
    d = db.personas.find_one({"_id": f["id"]})
    assert d["creado_por"]["uid"] == p.uid and d["cedula_origen"] is None and d["nac_aprox"]
    assert {"telefono", "sexo", "edad", "autorizacion"} <= set(d["avance"])
    a = db.auditoria.find_one({"accion": "crear", "entidad_id": f["id"]})
    assert a["uid"] == p.uid and "autorizacion" in a["completados"]
    # Otro planillero, la misma persona minutos después (con «forzar»): coincidencia por alta simultánea
    r = q.post("/api/personas", json={"nombre": "Eufemia Inventada Nueba", "telefono": "3017778899", "forzar": True})
    assert r.status_code == 201
    c = db.coincidencias.find_one({"motivo": "alta_simultanea"})
    assert c and {c["persona_id"], c["candidato_id"]} == {f["id"], r.json()["id"]}
    # Sin «forzar», las parecidas (por la clave fonética y el teléfono)
    r = q.post("/api/personas", json={"nombre": "Eufemia Inventada Nueva", "telefono": "3017778899"})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "parecidas"
    # Con Idempotency-Key, repetir el alta no crea otra ficha
    clave = {"Idempotency-Key": "alta-inventada-0001"}
    a1 = q.post("/api/personas", json={"nombre": "Fortunata Inventada Unica", "forzar": True}, headers=clave)
    a2 = q.post("/api/personas", json={"nombre": "Fortunata Inventada Unica", "forzar": True}, headers=clave)
    assert a1.status_code == a2.status_code == 201 and a1.json()["id"] == a2.json()["id"]
    assert db.personas.count_documents({"nombre": "FORTUNATA INVENTADA UNICA"}) == 1
