"""El administrador y el coordinador editan cualquier dato de un habitante y lo eliminan (pedido del administrador):

* Cambian o borran una cédula sin motivo (la auditoría dice «Corrección del administrador»), quitan una cédula anterior
  que no era de la persona, toman una cédula que otra ficha solo tenía como anterior si lo eligen (`tomar_anterior`;
  sin él, 409 `cedula_anterior_de_otra` para unirlas) y usan la de alguien que pidió la supresión si lo fuerzan y la
  misma petición registra la nueva autorización. La cédula actual de otra ficha activa sigue en 409. Una anterior que
  quitan o que toma otra ficha se desliga también de su `origen`: la importación y la supresión ya no la usan.
* Corrigen los dígitos de un número (los dos números en el cuerpo, nunca en la ruta): el correcto toma su lugar y el
  mal escrito queda retirado (una importación no lo reactiva). El formato se sigue validando.
* Corrigen y vacían los valores de un campo propio inactivo; registran un dato sensible sin una autorización por
  categoría (con los sensibles activos) y lo borran siempre. Un «No autoriza» los borra y, mientras la ficha siga en
  «no», no se registran. A un menor de edad no se le registran; si la ficha pasa a ser de un menor, lo guardado no se
  borra solo (la ficha avisa y A o K lo borran).
* Eliminan sin bloquear (registro errado o de prueba): se borra lo mismo que en la supresión, sin huellas.

P y C siguen con sus reglas. Solo datos inventados."""
import json
from pathlib import Path

import ayudas_agente as aa
import pytest
from app import db as bd
from app import modelo
from app.agente.herramientas import personas as hp
from app.agente.herramientas.base import ErrorHerramienta
from app.api.personas import es_suprimida
from ayudas_g1 import cedula, importar
from ayudas_g3 import autorizada, coordinador, persona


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
    # También si la ficha había quedado sin cédula: borrarla y volver a escribirla no la deja a la vez como anterior
    f = sesion.patch(f"/api/personas/{pid}", json={"cedula": None}).json()
    assert f["cedula"] is None and "96000111" in f["cedulas_anteriores"]
    f = sesion.patch(f"/api/personas/{pid}", json={"cedula": "96000111"}).json()
    assert f["cedula"] == "96000111" and set(f["cedulas_anteriores"]) == {"96000222", "96000333"}
    assert set(db.personas.find_one({"_id": pid})["cedulas_anteriores"]) == {"96000222", "96000333"}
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
    vieja = persona(db, nombre="DIONISIA INVENTADA DIGITO", cedula="96002111", cedulas_anteriores=["96002999"],
                    lugar_texto="VEREDA INVENTADA")
    duena = persona(db, nombre="EDELMIRA INVENTADA DUENA")
    # P sigue con el 409 de siempre, aunque mande el indicador
    r = como("planillero").patch(f"/api/personas/{duena}", json={"cedula": "96002999", "tomar_anterior": True})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cedula_ocupada"
    # A y K, sin elegir: 409 propio con la otra ficha (pueden ser la misma persona) y nada cambia
    for cli in (sesion, coordinador(sesion.app, db)):
        r = cli.patch(f"/api/personas/{duena}", json={"cedula": "96002999"})
        d = r.json()["detail"]
        assert r.status_code == 409 and d["codigo"] == "cedula_anterior_de_otra", r.text
        assert (d["id"], d["nombre"], d["lugar"]) == (vieja, "DIONISIA INVENTADA DIGITO", "VEREDA INVENTADA")
    assert db.personas.find_one({"_id": vieja})["cedulas_anteriores"] == ["96002999"]
    assert not db.personas.find_one({"_id": duena}).get("cedula")
    assert db.auditoria.count_documents({"accion": "quitar_cedula_anterior", "entidad_id": vieja}) == 0
    # «Es otra persona: tomarla»: deja de ser anterior en la otra ficha, con su auditoría (enmascarada)
    r = sesion.patch(f"/api/personas/{duena}", json={"cedula": "96002999", "tomar_anterior": True})
    assert r.status_code == 200, r.text
    assert r.json()["cedula"] == "96002999"
    assert db.personas.find_one({"_id": vieja})["cedulas_anteriores"] == []
    a = db.auditoria.find_one({"accion": "quitar_cedula_anterior", "entidad_id": vieja})
    assert a and "96002999" not in a["detalle"] and json.loads(a["detalle"])["paso_a"] == duena
    # La cédula actual de otra ficha activa sigue en 409, también para A (son personas distintas o hay que unirlas)
    otra = persona(db, nombre="FELICIANA INVENTADA OTRA")
    r = sesion.patch(f"/api/personas/{otra}", json={"cedula": "96002111", "tomar_anterior": True})
    d = r.json()["detail"]
    assert r.status_code == 409 and d["codigo"] == "cedula_ocupada" and d["id"] == vieja and d["nombre"]


def test_la_anterior_de_otra_ficha_deja_unir_un_duplicado(sesion):
    """B tuvo una TI (ahora anterior) y sacó la CC; C es su duplicado sin cédula, con una coincidencia pendiente. A
    escribe la TI en C: el 409 no toca nada, la coincidencia sigue pendiente y las dos fichas se pueden unir."""
    db = sesion.app.state.db
    b = persona(db, nombre="JUAN INVENTADO DUPLICADO", cedula="97100222", cedulas_anteriores=["97100999"])
    c = persona(db, nombre="JUAN INVENTADO DUPLICADO")
    db.coincidencias.insert_one({"_id": 1, "persona_id": b, "candidato_id": c, "estado": "pendiente", "puntaje": 0.9})
    r = sesion.patch(f"/api/personas/{c}", json={"cedula": "97100999"})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cedula_anterior_de_otra"
    assert r.json()["detail"]["id"] == b
    assert db.coincidencias.find_one({"_id": 1})["estado"] == "pendiente"
    assert db.personas.find_one({"_id": b})["cedulas_anteriores"] == ["97100999"]
    # «Unir con esa ficha»
    r = sesion.post(f"/api/personas/{c}/fusionar", json={"con_id": b})
    assert r.status_code == 200, r.text


def test_el_asistente_no_toma_la_anterior_de_otra_ficha(sesion):
    """editar_persona nunca manda `tomar_anterior`: recibe el 409 sin el nombre ni el lugar de la otra ficha."""
    db = sesion.app.state.db
    b = persona(db, nombre="TIMOTEA INVENTADA ANTERIOR", cedula="97200222", cedulas_anteriores=["97200999"],
                lugar_texto="VEREDA INVENTADA")
    autorizada(db, b)
    c = persona(db, nombre="URSULINA INVENTADA SIN CEDULA")
    autorizada(db, c)
    herramienta = next(h for h in hp.HERRAMIENTAS if h.nombre == "editar_persona")
    ctx = aa.contexto(sesion.app, sesion)
    with pytest.raises(ErrorHerramienta) as e:
        aa.correr(sesion, aa.ejecutar, herramienta, ctx, {"persona_id": c, "modo": "reemplazar",
                                                         "cambios": {"cedula": "97200999"}})
    texto = e.value.para_modelo()
    assert e.value.codigo == "cedula_anterior_de_otra" and e.value.detalle == {"id": b}
    assert "TIMOTEA" not in texto and "VEREDA" not in texto and "97200999" not in texto
    assert db.personas.find_one({"_id": b})["cedulas_anteriores"] == ["97200999"]
    assert not db.personas.find_one({"_id": c}).get("cedula")


def test_la_anterior_quitada_o_tomada_se_desliga_del_origen(sesion, tmp_path):
    """Una anterior que llegó por la base «cedulas» queda también en el `origen` de la ficha. Al tomarla otra ficha (o
    al quitarla con ✕) se desliga de ese origen: la importación lleva la fila a la dueña y suprimir la ficha vieja no
    deja la huella de una cédula que hoy es de otra persona."""
    db = sesion.app.state.db
    x, y = "96009111", "96009222"
    importar(db, tmp_path, cedulas=[cedula(x, "BONIFACIA INVENTADA ERRADA", telefono="3009990001")], nombre="a")
    vieja = db.personas.find_one({"cedula": x})["_id"]
    assert sesion.patch(f"/api/personas/{vieja}", json={"cedula": y}).json()["cedulas_anteriores"] == [x]
    duena = persona(db, nombre="CRESCENCIA INVENTADA DUENA")
    r = sesion.patch(f"/api/personas/{duena}", json={"cedula": x, "tomar_anterior": True})
    assert r.status_code == 200, r.text
    d = db.personas.find_one({"_id": vieja})
    assert d["cedulas_anteriores"] == []
    assert [(o["fuente"], o.get("clave"), o.get("cedula")) for o in d["origen"]] == [("cedulas", None, None)]
    assert d["origen"][0]["datos"]  # lo leído de la fila se conserva
    # La importación lleva la fila a la dueña (antes: conflicto «cedula_anterior» en la ficha vieja)
    importar(db, tmp_path, cedulas=[cedula(x, "CRESCENCIA INVENTADA DUENA", telefono="3009990002")], nombre="b")
    assert db.conflictos_cedula.count_documents({"persona_id": vieja}) == 0
    assert "3009990002" in [t["numero"] for t in db.personas.find_one({"_id": duena})["telefonos"]]
    # Suprimir la ficha vieja no bloquea la cédula de la dueña (la suya sí queda bloqueada)
    assert sesion.delete(f"/api/personas/{vieja}").status_code == 200
    assert not es_suprimida(db, x) and es_suprimida(db, y)
    # Aunque el origen todavía la tuviera (una ficha de antes de este arreglo), no deja su huella
    otra = persona(db, nombre="DIGNA INVENTADA VIEJA", cedula="96009333",
                   origen=[{"fuente": "cedulas", "clave": "96009444", "cedula": "96009444", "datos": {}}])
    persona(db, nombre="DIGNA INVENTADA DUENA", cedula="96009444")
    assert sesion.delete(f"/api/personas/{otra}").status_code == 200
    assert not es_suprimida(db, "96009444") and es_suprimida(db, "96009333")
    # Quitarla con ✕ también la desliga (y no toca los demás registros)
    q = persona(db, nombre="EVARISTA INVENTADA QUITA", cedula="96009555", cedulas_anteriores=["96009666"],
                origen=[{"fuente": "planilla", "clave": "96009666", "cedula": "96009666", "datos": {"n": 1}},
                        {"fuente": "cedulas", "clave": "96009555", "cedula": "96009555", "datos": {}}])
    assert sesion.post(f"/api/personas/{q}/cedulas-anteriores/quitar", json={"cedula": "96009666"}).status_code == 200
    assert [(o.get("clave"), o.get("cedula"), o["datos"]) for o in db.personas.find_one({"_id": q})["origen"]] == [
        (None, None, {"n": 1}), ("96009555", "96009555", {})]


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


def test_un_si_de_antes_de_la_supresion_no_basta(sesion):
    """La ficha B ya estaba en «sí» antes de que otra ficha con esa cédula pidiera la supresión: forzar exige que la
    misma petición registre la nueva autorización (un evento nuevo), como en el alta."""
    db = sesion.app.state.db
    b = persona(db, nombre="HIGINIA INVENTADA DUPLICADA")
    r = sesion.post(f"/api/personas/{b}/autorizacion", json={"estado": "si", "medio": "escrito", "canales": ["visita"],
                                                             "evidencia": "Formato inventado"})
    assert r.status_code == 200 and r.json()["consentimiento"] == "si"
    ida = persona(db, nombre="HIGINIA INVENTADA SUPRIMIDA", cedula="96003777")
    assert sesion.delete(f"/api/personas/{ida}").status_code == 200
    k = coordinador(sesion.app, db)
    r = k.patch(f"/api/personas/{b}", json={"cedula": "96003777", "forzar_suprimida": True})
    assert r.status_code == 422 and "autorización" in r.json()["detail"]
    assert not db.personas.find_one({"_id": b}).get("cedula")
    n = db.autorizaciones.count_documents({"persona_id": b})
    r = k.patch(f"/api/personas/{b}", json={"cedula": "96003777", "forzar_suprimida": True, "consentimiento": "si"})
    assert r.status_code == 200, r.text
    assert r.json()["cedula"] == "96003777" and r.json()["consentimiento"] == "si"
    assert db.autorizaciones.count_documents({"persona_id": b}) == n + 1


# ───────────────────────────── Teléfonos ─────────────────────────────

def test_corregir_un_numero(sesion, como):
    db = sesion.app.state.db
    pid = persona(db, nombre="HERMELINDA INVENTADA NUMERO", telefono="3001234560", telefono2="3001234561")
    sesion.patch(f"/api/personas/{pid}/telefonos/3001234560", json={"estado": "confirmado", "whatsapp": True,
                                                                     "nota": "Contestó ella"})
    ruta = f"/api/personas/{pid}/telefonos/corregir"
    # Los dos números van en el cuerpo: la ruta queda en los registros del borde y no lleva ninguno
    assert not [x.path for x in sesion.app.routes if getattr(x, "path", "").endswith("{numero}/corregir")]
    # P y C no corrigen; el número que no está: 404
    for rol in ("planillero", "consultor"):
        r = como(rol).post(ruta, json={"anterior": "3001234560", "numero": "3001234569"})
        assert r.status_code == 403, rol
    assert sesion.post(ruta, json={"anterior": "3009990000", "numero": "3001234569"}).status_code == 404
    # El formato se valida como siempre: un solo número válido
    for malo in ("30012345", "300 123 4569 / 310 222 3333"):
        assert sesion.post(ruta, json={"anterior": "3001234560", "numero": malo}).status_code == 422
    # Un número que ya está en la ficha se maneja desde su menú
    assert sesion.post(ruta, json={"anterior": "3001234560", "numero": "3001234561"}).status_code == 409
    f = sesion.post(ruta, json={"anterior": "3001234560", "numero": "300 123 4569"}).json()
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
    f = k.post(ruta, json={"anterior": "3001234561", "numero": "3001234562"}).json()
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


def test_a_y_k_registran_y_borran_datos_sensibles_sin_autorizacion_por_categoria(sesion, como):
    """Todas las personas autorizaron el tratamiento de sus datos: con los sensibles activos, A y K registran cualquier
    categoría sin una autorización por categoría (antes: 422 «no autorizó», también para A). Apagados, solo borran."""
    db = sesion.app.state.db
    k = coordinador(sesion.app, db)
    pid = persona(db, nombre="JOSEFINA INVENTADA SENSIBLE", tipo_documento="CC")
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    # Sin ninguna categoría autorizada, A guarda un valor y K otro
    r = sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal"}})
    assert r.status_code == 200, r.text
    assert r.json()["sensibles_autorizados"] == [] and r.json()["sensibles_registrados"] == ["etnia"]
    assert k.patch(f"/api/personas/{pid}", json={"sensibles": {"discapacidad": "Visual"}}).status_code == 200
    assert sesion.get(f"/api/personas/{pid}/sensibles").json()["sensibles"] == {"etnia": "Raizal",
                                                                               "discapacidad": "Visual"}
    # Un valor guardado: P no lo vacía (pide la corrección); A lo borra
    db.personas.update_one({"_id": pid}, {"$set": {"sensibles.victima": "Sí"}})
    p = como("planillero")
    r = p.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": None}})
    assert r.status_code == 422 and "vaciar" in r.json()["detail"]
    assert db.personas.find_one({"_id": pid})["sensibles"]["victima"] == "Sí"
    r = sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": None, "etnia": None, "discapacidad": None}})
    assert r.status_code == 200, r.text
    assert r.json()["sensibles_registrados"] == [] and db.personas.find_one({"_id": pid})["sensibles"] == {}
    # Con los sensibles apagados, A y K solo pueden borrar
    db.personas.update_one({"_id": pid}, {"$set": {"sensibles.etnia": "Raizal"}})
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": False}})
    for quien in (sesion, k):
        r = quien.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Rrom"}})
        assert r.status_code == 422 and "desactivados" in r.json()["detail"]
    assert sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": None}}).status_code == 200
    assert db.personas.find_one({"_id": pid})["sensibles"] == {}


def test_no_autoriza_borra_los_sensibles_y_ya_no_se_registran(sesion, como):
    """Un «No autoriza» explícito sigue borrando los datos sensibles; mientras la ficha siga en «no», nadie le registra
    uno nuevo (P ni siquiera edita su ficha): hace falta un «Sí autoriza» nuevo o que A corrija a «Pendiente» (abajo)."""
    db = sesion.app.state.db
    pid = persona(db, nombre="EUSEBIA INVENTADA NO AUTORIZA", tipo_documento="CC")
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    r = sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal", "victima": "Sí"}})
    assert r.status_code == 200, r.text
    r = sesion.post(f"/api/personas/{pid}/autorizacion", json={"estado": "no"})
    assert r.status_code == 200, r.text
    assert r.json()["sensibles_registrados"] == []
    d = db.personas.find_one({"_id": pid})
    assert d["consentimiento"] == "no" and d["sensibles"] == {}
    r = sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}})
    assert r.status_code == 422 and "no autorizó" in r.json()["detail"]
    assert como("planillero").patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}}).status_code == 409
    assert db.personas.find_one({"_id": pid})["sensibles"] == {}
    # Con un «Sí autoriza» nuevo se vuelven a registrar
    assert sesion.post(f"/api/personas/{pid}/autorizacion", json={"estado": "si"}).status_code == 200
    assert sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}}).status_code == 200
    assert db.personas.find_one({"_id": pid})["sensibles"] == {"victima": "Sí"}


def test_no_autoriza_corregido_a_pendiente_cuenta_como_los_demas(sesion, como):
    """Si A corrige un «No autoriza» a «Todavía no responde» (pendiente), la ficha cuenta como las demás, igual que en el
    resto del sistema: se le registran datos sensibles sin otro «sí» (decisión del responsable, en el README)."""
    db = sesion.app.state.db
    pid = persona(db, nombre="FILOMENA INVENTADA CORREGIDA", tipo_documento="CC")
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    assert sesion.post(f"/api/personas/{pid}/autorizacion", json={"estado": "no"}).status_code == 200
    assert sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}}).status_code == 422
    assert sesion.post(f"/api/personas/{pid}/autorizacion", json={"estado": "pendiente"}).status_code == 200
    assert db.personas.find_one({"_id": pid})["consentimiento"] == "pendiente"
    assert como("planillero").patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}}).status_code == 200
    assert sesion.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal"}}).status_code == 200
    assert db.personas.find_one({"_id": pid})["sensibles"] == {"victima": "Sí", "etnia": "Raizal"}
    assert "«Pendiente», vuelven a registrarse" in (Path(__file__).parents[1] / "README.md").read_text()


def test_a_un_menor_no_se_le_registran_datos_sensibles(sesion, como):
    """Ley 1581, art. 7: con los sensibles activos y sin autorización por categoría, a un menor de edad (TI o menos de
    18 años) nadie le registra un dato sensible, ni siquiera A o K. Borrar uno guardado sí se puede (A y K)."""
    db = sesion.app.state.db
    k = coordinador(sesion.app, db)
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    ti = persona(db, nombre="TEODORA INVENTADA MENOR", tipo_documento="TI", sensibles={"victima": "Sí"})
    nino = persona(db, nombre="PRUDENCIO INVENTADO MENOR", tipo_documento="CC", edad=12)
    for pid in (ti, nino):
        for quien in (sesion, k, como("planillero")):
            r = quien.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal"}})
            assert r.status_code in (403, 409, 422), r.text
            if r.status_code == 422:
                assert "menor de edad" in r.json()["detail"]
        assert "etnia" not in (db.personas.find_one({"_id": pid}).get("sensibles") or {})
    r = sesion.patch(f"/api/personas/{ti}", json={"sensibles": {"etnia": "Raizal"}})
    assert r.status_code == 422 and "menor de edad" in r.json()["detail"]
    # Borrar lo guardado sí
    r = sesion.patch(f"/api/personas/{ti}", json={"sensibles": {"victima": None}})
    assert r.status_code == 200, r.text
    assert db.personas.find_one({"_id": ti})["sensibles"] == {}
    # La edad que llega en la misma petición también cuenta
    adulta = persona(db, nombre="CASIMIRA INVENTADA ADULTA", tipo_documento="CC", edad=40)
    r = sesion.patch(f"/api/personas/{adulta}", json={"edad": 12, "sensibles": {"etnia": "Raizal"}})
    assert r.status_code == 422 and "menor de edad" in r.json()["detail"]
    assert not (db.personas.find_one({"_id": adulta}).get("sensibles") or {})
    assert sesion.patch(f"/api/personas/{adulta}", json={"sensibles": {"etnia": "Raizal"}}).status_code == 200


def test_la_ficha_que_pasa_a_ser_de_un_menor_conserva_lo_guardado_y_no_recibe_mas(sesion, como):
    """Los datos se registraron cuando la ficha no decía la edad; si después llega una edad, una fecha o una TI de menor
    (una edición, una importación, una unión de fichas), lo guardado no se borra solo (un error de digitación no debe
    borrar nada): la ficha queda de menor, nadie le registra uno nuevo y A o K lo borran si la edad es correcta."""
    db = sesion.app.state.db
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    p = como("planillero")
    pid = persona(db, nombre="AURELIANA INVENTADA SIN EDAD", tipo_documento="CC")
    assert p.patch(f"/api/personas/{pid}", json={"sensibles": {"etnia": "Raizal"}}).status_code == 200
    r = p.patch(f"/api/personas/{pid}", json={"fecha_nacimiento": "2016-03-01"})
    assert r.status_code == 200, r.text
    assert r.json()["menor"] is True and r.json()["sensibles_registrados"] == ["etnia"]
    bd.derivar(db, [pid])  # lo derivado (importación, unión, calidad) tampoco lo borra
    assert db.personas.find_one({"_id": pid})["sensibles"] == {"etnia": "Raizal"}
    for quien in (p, sesion):
        r = quien.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}})
        assert r.status_code == 422 and "menor de edad" in r.json()["detail"]
    # Si la fecha estaba mal, se corrige y todo sigue igual; si estaba bien, A borra lo guardado
    assert sesion.patch(f"/api/personas/{pid}", json={"fecha_nacimiento": "1986-03-01"}).status_code == 200
    assert p.patch(f"/api/personas/{pid}", json={"sensibles": {"victima": "Sí"}}).status_code == 200
    ti = persona(db, nombre="BALBINA INVENTADA CON TI", tipo_documento="TI", sensibles={"victima": "Sí"})
    r = sesion.patch(f"/api/personas/{ti}", json={"sensibles": {"victima": None}})
    assert r.status_code == 200 and db.personas.find_one({"_id": ti})["sensibles"] == {}


def test_la_regla_de_menores_mira_la_ficha_como_queda(sesion):
    """Si la misma petición deja la ficha sin edad ni fecha, el nacimiento aproximado viejo (de una edad de menor mal
    escrita) ya no cuenta: el dato se registra."""
    db = sesion.app.state.db
    db.meta.update_one({"_id": "ajustes"}, {"$set": {"sensibles_activos": True}}, upsert=True)
    pid = persona(db, nombre="CRESCENCIA INVENTADA EDAD ERRADA", tipo_documento="CC", edad=12)
    bd.derivar(db, [pid])
    assert modelo.es_menor(db.personas.find_one({"_id": pid}))
    r = sesion.patch(f"/api/personas/{pid}", json={"edad": None, "sensibles": {"etnia": "Raizal"}})
    assert r.status_code == 200, r.text
    d = db.personas.find_one({"_id": pid})
    assert d.get("edad") is None and not modelo.es_menor(d) and d["sensibles"] == {"etnia": "Raizal"}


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
