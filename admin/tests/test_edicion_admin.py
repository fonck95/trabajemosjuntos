"""El administrador y el coordinador editan cualquier dato de un habitante y lo eliminan (pedido del administrador):

* Cambian o borran una cédula sin motivo (la auditoría dice «Corrección del administrador»), quitan una cédula anterior
  que no era de la persona, toman una cédula que otra ficha solo tenía como anterior y usan la de alguien que pidió la
  supresión si lo fuerzan y el titular volvió a autorizar. La cédula actual de otra ficha activa sigue en 409.
* Corrigen los dígitos de un número: el correcto toma su lugar y el mal escrito queda retirado (una importación no lo
  reactiva). El formato se sigue validando.
* Corrigen y vacían los valores de un campo propio inactivo y borran un dato sensible aun sin autorización.
* Eliminan sin bloquear (registro errado o de prueba): se borra lo mismo que en la supresión, sin huellas.

P y C siguen con sus reglas. Solo datos inventados."""
import json
from pathlib import Path

from app import modelo
from ayudas_g3 import coordinador, persona


def _nums(f):
    return [(t["numero"], t["estado"]) for t in f["telefonos"]]


# ───────────────────────────── Cédula ─────────────────────────────

def test_a_y_k_cambian_y_borran_la_cedula_sin_motivo(sesion, como):
    db = sesion.app.state.db
    k = coordinador(sesion.app, db)
    pid = persona(db, nombre="ADALGISA INVENTADA CEDULA", cedula="96000111", tipo_documento="CC")
    # Borrarla (antes, 422 por el motivo): la de antes queda como anterior
    r = sesion.patch(f"/api/personas/{pid}", json={"cedula": None, "base": {"cedula": "96000111"}})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["cedula"] is None and f["cedulas_anteriores"] == ["96000111"]
    a = db.auditoria.find_one({"accion": "editar", "entidad_id": pid})
    assert "Corrección del administrador" in a["detalle"] and "96000111" not in a["detalle"]
    # El coordinador la llena y la cambia, con su motivo si lo escribe
    assert k.patch(f"/api/personas/{pid}", json={"cedula": "96000222"}).json()["cedula"] == "96000222"
    f = k.patch(f"/api/personas/{pid}", json={"cedula": "96000333", "motivo_cambio_cedula": "Digitación"}).json()
    assert f["cedula"] == "96000333" and set(f["cedulas_anteriores"]) == {"96000111", "96000222"}
    a = db.auditoria.find_one({"accion": "editar", "entidad_id": pid, "uid": k.uid}, sort=[("_id", -1)])
    assert "Digitación" in a["detalle"] and "96000333" not in a["detalle"]
    # Volver a una cédula anterior de la misma ficha la saca de las anteriores
    f = sesion.patch(f"/api/personas/{pid}", json={"cedula": "96000111"}).json()
    assert f["cedula"] == "96000111" and set(f["cedulas_anteriores"]) == {"96000222", "96000333"}
    # P sigue sin cambiarla (403) ni puede mandar el motivo
    p = como("planillero")
    r = p.patch(f"/api/personas/{pid}", json={"cedula": None})
    assert r.status_code == 403 and r.json()["detail"]["campo"] == "cedula"


def test_quitar_una_cedula_anterior(sesion, como):
    db = sesion.app.state.db
    pid = persona(db, nombre="BELARMINA INVENTADA ANTERIOR", cedula="96001111", cedulas_anteriores=["96001999"])
    # Ocupada mientras sea anterior
    r = sesion.post("/api/personas", json={"nombre": "Otra Inventada Anterior", "cedula": "96001999", "forzar": True})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cedula_ocupada"
    # P y C no la quitan
    for rol in ("planillero", "consultor"):
        r = como(rol).post(f"/api/personas/{pid}/cedulas-anteriores/quitar", json={"cedula": "96001999"})
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "permiso", rol
    # Una que no está: 404; la cédula va en el cuerpo, nunca en la ruta
    assert sesion.post(f"/api/personas/{pid}/cedulas-anteriores/quitar", json={"cedula": "96001888"}).status_code == 404
    r = sesion.post(f"/api/personas/{pid}/cedulas-anteriores/quitar", json={"cedula": "96001999"})
    assert r.status_code == 200 and r.json()["cedulas_anteriores"] == []
    a = db.auditoria.find_one({"accion": "quitar_cedula_anterior", "entidad_id": pid})
    assert a and "96001999" not in a["detalle"] and "999" in a["detalle"] and a["campos"] == ["cedula"]
    # Ya está libre
    r = sesion.post("/api/personas", json={"nombre": "Otra Inventada Anterior", "cedula": "96001999", "forzar": True})
    assert r.status_code == 201, r.text
    # El coordinador también
    otra = persona(db, nombre="CANDELARIA INVENTADA ANTERIOR", cedula="96001222", cedulas_anteriores=["96001333"])
    k = coordinador(sesion.app, db)
    assert k.post(f"/api/personas/{otra}/cedulas-anteriores/quitar", json={"cedula": "96001333"}).json()[
        "cedulas_anteriores"] == []


def test_a_toma_la_cedula_que_otra_ficha_tenia_como_anterior(sesion, como):
    db = sesion.app.state.db
    vieja = persona(db, nombre="DIONISIA INVENTADA DIGITO", cedula="96002111", cedulas_anteriores=["96002999"])
    duena = persona(db, nombre="EDELMIRA INVENTADA DUENA")
    # P sigue con el 409
    r = como("planillero").patch(f"/api/personas/{duena}", json={"cedula": "96002999"})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cedula_ocupada"
    # A la toma: deja de ser anterior en la otra ficha, con su auditoría (enmascarada)
    r = sesion.patch(f"/api/personas/{duena}", json={"cedula": "96002999"})
    assert r.status_code == 200, r.text
    assert r.json()["cedula"] == "96002999"
    assert db.personas.find_one({"_id": vieja})["cedulas_anteriores"] == []
    a = db.auditoria.find_one({"accion": "quitar_cedula_anterior", "entidad_id": vieja})
    assert a and "96002999" not in a["detalle"] and json.loads(a["detalle"])["paso_a"] == duena
    # La cédula actual de otra ficha activa sigue en 409, también para A (son personas distintas o hay que unirlas)
    otra = persona(db, nombre="FELICIANA INVENTADA OTRA")
    r = sesion.patch(f"/api/personas/{otra}", json={"cedula": "96002111"})
    d = r.json()["detail"]
    assert r.status_code == 409 and d["codigo"] == "cedula_ocupada" and d["id"] == vieja and d["nombre"]


def test_a_fuerza_la_cedula_de_quien_pidio_la_supresion(sesion, como):
    db = sesion.app.state.db
    ida = persona(db, nombre="GENOVEVA INVENTADA SUPRIMIDA", cedula="96003111")
    assert sesion.delete(f"/api/personas/{ida}").status_code == 200  # supresión: deja huella
    vuelve = persona(db, nombre="GENOVEVA INVENTADA VUELVE")
    # Sin forzar: 409 para todos; P no puede forzarla
    assert sesion.patch(f"/api/personas/{vuelve}", json={"cedula": "96003111"}).json()["detail"]["codigo"] == "suprimida"
    r = como("planillero").patch(f"/api/personas/{vuelve}", json={"cedula": "96003111", "forzar_suprimida": True})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "suprimida"
    # A la fuerza, pero el titular tiene que haber vuelto a autorizar
    r = sesion.patch(f"/api/personas/{vuelve}", json={"cedula": "96003111", "forzar_suprimida": True})
    assert r.status_code == 422 and "autorización" in r.json()["detail"]
    r = sesion.patch(f"/api/personas/{vuelve}", json={"cedula": "96003111", "forzar_suprimida": True,
                                                     "consentimiento": "si"})
    assert r.status_code == 200, r.text
    assert r.json()["cedula"] == "96003111" and r.json()["consentimiento"] == "si"
    a = db.auditoria.find_one({"accion": "editar", "entidad_id": vuelve})
    assert json.loads(a["detalle"])["suprimida_forzada"] is True and "96003111" not in a["detalle"]


# ───────────────────────────── Teléfonos ─────────────────────────────

def test_corregir_un_numero(sesion, como):
    db = sesion.app.state.db
    pid = persona(db, nombre="HERMELINDA INVENTADA NUMERO", telefono="3001234560", telefono2="3001234561")
    sesion.patch(f"/api/personas/{pid}/telefonos/3001234560", json={"estado": "confirmado", "whatsapp": True,
                                                                     "nota": "Contestó ella"})
    # P y C no corrigen; el número que no está: 404
    for rol in ("planillero", "consultor"):
        r = como(rol).post(f"/api/personas/{pid}/telefonos/3001234560/corregir", json={"numero": "3001234569"})
        assert r.status_code == 403, rol
    assert sesion.post(f"/api/personas/{pid}/telefonos/3009990000/corregir", json={"numero": "3001234569"}).status_code == 404
    # El formato se valida como siempre: un solo número válido
    for malo in ("30012345", "300 123 4569 / 310 222 3333"):
        assert sesion.post(f"/api/personas/{pid}/telefonos/3001234560/corregir", json={"numero": malo}).status_code == 422
    # Un número que ya está en la ficha se maneja desde su menú
    assert sesion.post(f"/api/personas/{pid}/telefonos/3001234560/corregir",
                       json={"numero": "3001234561"}).status_code == 409
    f = sesion.post(f"/api/personas/{pid}/telefonos/3001234560/corregir", json={"numero": "300 123 4569"}).json()
    # El correcto toma su lugar (principal), su estado, su WhatsApp y su nota; el mal escrito queda retirado al final
    assert _nums(f) == [("3001234569", "confirmado"), ("3001234561", "sin_verificar"), ("3001234560", "retirado")]
    assert f["telefono"] == "3001234569" and f["telefono2"] == "3001234561"
    t = db.personas.find_one({"_id": pid})["telefonos"][0]
    assert (t["whatsapp"], t["nota"], t["fuentes"], t["tipo"]) == (True, "Contestó ella", ["panel"], "celular")
    a = db.auditoria.find_one({"accion": "telefono_corregir", "entidad_id": pid})
    assert "3001234560" not in a["detalle"] and "3001234569" not in a["detalle"] and a["campos"] == ["telefono"]
    # Una importación que trae el mal escrito no lo reactiva
    db.personas.update_one({"_id": pid}, modelo.expr_unir_telefonos(["3001234560"]))
    d = db.personas.find_one({"_id": pid})
    assert ("3001234560", "retirado") in [(t["numero"], t["estado"]) for t in d["telefonos"]] and len(d["telefonos"]) == 3
    # Uno que no era usable (equivocado por la digitación) vuelve a «sin verificar» al corregirlo
    sesion.patch(f"/api/personas/{pid}/telefonos/3001234561", json={"estado": "equivocado"})
    k = coordinador(sesion.app, db)
    f = k.post(f"/api/personas/{pid}/telefonos/3001234561/corregir", json={"numero": "3001234562"}).json()
    assert ("3001234562", "sin_verificar") in _nums(f) and ("3001234561", "retirado") in _nums(f)
    assert f["telefono2"] == "3001234562"


# ───────────────────────────── Campos propios y datos sensibles ─────────────────────────────

def test_a_corrige_y_vacia_un_campo_propio_inactivo(sesion, como):
    db = sesion.app.state.db
    c = sesion.post("/api/campos", json={"etiqueta": "Vereda de origen inventada", "tipo": "texto"}).json()
    c["id"] = db.campos.find_one({"clave": c["clave"]})["_id"]
    pid = persona(db, nombre="ISIDORA INVENTADA CAMPO")
    assert sesion.patch(f"/api/personas/{pid}", json={"extra": {c["clave"]: "La Ciénaga"}}).status_code == 200
    assert sesion.patch(f"/api/campos/{c['id']}", json={"activo": False}).status_code == 200
    # P no lo toca (se ignora, como siempre)
    como("planillero").patch(f"/api/personas/{pid}", json={"extra": {c["clave"]: "Otra"}})
    assert db.personas.find_one({"_id": pid})["extra"] == {c["clave"]: "La Ciénaga"}
    # A lo corrige y lo vacía
    f = sesion.patch(f"/api/personas/{pid}", json={"extra": {c["clave"]: "El Dique"}}).json()
    assert f["extra"] == {c["clave"]: "El Dique"}
    f = sesion.patch(f"/api/personas/{pid}", json={"extra": {c["clave"]: None}}).json()
    assert c["clave"] not in (f.get("extra") or {})


def test_a_borra_un_dato_sensible_y_lo_autoriza_en_la_autorizacion(sesion, como):
    db = sesion.app.state.db
    pid = persona(db, nombre="JOSEFINA INVENTADA SENSIBLE", tipo_documento="CC")
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    # A registra la autorización de una categoría (por escrito) y guarda el valor
    r = sesion.post(f"/api/personas/{pid}/autorizacion", json={"estado": "si", "medio": "escrito", "canales": ["visita"],
                                                               "sensibles": ["etnia"], "evidencia": "Formato 9"})
    assert r.status_code == 200 and r.json()["sensibles_autorizados"] == ["etnia"]
    assert sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal"}}).status_code == 200
    assert sesion.get(f"/api/personas/{pid}/sensibles").json()["sensibles"] == {"etnia": "Raizal"}
    # Un valor de una categoría sin autorizar (de antes): P no lo toca; A lo borra
    db.personas.update_one({"_id": pid}, {"$set": {"sensibles.victima": "Sí"}})
    p = como("planillero")
    r = p.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": None}})
    assert r.status_code == 422 and "no autorizó" in r.json()["detail"]
    r = sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": None, "etnia": None}})
    assert r.status_code == 200, r.text
    assert r.json()["sensibles_registrados"] == [] and db.personas.find_one({"_id": pid})["sensibles"] == {}
    # Poner un valor sin autorización sigue siendo 422, también para A (Ley 1581, art. 6)
    r = sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}})
    assert r.status_code == 422 and "no autorizó" in r.json()["detail"]
    # Con los sensibles apagados A solo puede borrar
    db.personas.update_one({"_id": pid}, {"$set": {"sensibles.etnia": "Raizal"}})
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": False}})
    assert sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Rrom"}}).status_code == 422
    assert sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": None}}).status_code == 200
    assert db.personas.find_one({"_id": pid})["sensibles"] == {}


# ───────────────────────────── Eliminar ─────────────────────────────

def test_eliminar_sin_bloquear_borra_lo_mismo_y_deja_volver_a_registrar(sesion, como):
    db = sesion.app.state.db
    pid = persona(db, nombre="LEOCADIA INVENTADA DE PRUEBA", cedula="96004111", telefono="3004440000",
                  notas=[{"id": "n1", "texto": "Nota inventada"}])
    unida = persona(db, nombre="LEOCADIA INVENTADA DE PRUEBA BIS", fusionada_en=pid)
    db.acercamientos.insert_one({"_id": 1, "persona_id": pid, "nota": "Llamada inventada", "telefono": "3004440000",
                                 "uid": 0, "canal": "llamada", "resultado": "contesto"})
    db.idempotencia.insert_one({"_id": "0:prueba", "persona_id": pid})
    antes = db.suprimidos.count_documents({})
    # P y C no eliminan
    for rol in ("planillero", "consultor"):
        assert como(rol).delete(f"/api/personas/{pid}", params={"bloquear": 0}).status_code == 403
    r = sesion.delete(f"/api/personas/{pid}", params={"bloquear": 0})
    assert r.status_code == 200 and r.json() == {"ok": True}
    for i in (pid, unida):
        d = db.personas.find_one({"_id": i})
        assert d["eliminado"] is True and d["nombre"] == "SUPRIMIDO" and not d.get("cedula") and not d.get("notas")
    ac = db.acercamientos.find_one({"_id": 1})
    assert ac["persona_id"] is None and ac["nota"] is None and ac["telefono"] is None and ac["suprimido"] is True
    assert db.idempotencia.count_documents({"persona_id": pid}) == 0
    # Sin huellas: la misma persona se puede volver a registrar
    assert db.suprimidos.count_documents({}) == antes
    r = como("planillero").post("/api/personas", json={"nombre": "Leocadia Inventada De Prueba", "cedula": "96004111",
                                                       "telefono": "3004440000", "forzar": True})
    assert r.status_code == 201, r.text
    # Se audita aparte: no es una supresión de Ley 1581 ni cuenta en el indicador «Supresiones»
    a = db.auditoria.find_one({"accion": "eliminar_persona", "entidad_id": pid})
    assert json.loads(a["detalle"]) == {"fichas": 2} and "reuniones" not in a
    assert db.auditoria.count_documents({"accion": "suprimir", "entidad_id": pid}) == 0
    assert sesion.get("/api/yo/indicadores").json()["administracion"]["supresiones"] == 0
    assert "eliminar_persona: 'eliminó'" in (Path(__file__).parents[1] / "web/js/vistas/panel.js").read_text()
    # Por defecto sigue siendo la supresión (Ley 1581): deja huella y bloquea; el coordinador también la hace
    otra = persona(db, nombre="MACARIA INVENTADA SUPRIME", cedula="96004222")
    k = coordinador(sesion.app, db)
    assert k.delete(f"/api/personas/{otra}").status_code == 200
    assert db.suprimidos.count_documents({}) > antes
    a = db.auditoria.find_one({"accion": "suprimir", "entidad_id": otra})
    assert json.loads(a["detalle"]) == {"fichas": 1}
    assert k.get("/api/yo/indicadores").json()["administracion"]["supresiones"] == 1
    r = sesion.post("/api/personas", json={"nombre": "Macaria Inventada Suprime", "cedula": "96004222", "forzar": True})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "suprimida"
