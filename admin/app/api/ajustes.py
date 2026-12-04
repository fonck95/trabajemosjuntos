"""Ajustes del panel (política de contacto, aviso de privacidad, presupuestos, sesiones, elección vigente, el
asistente…), catálogo de puestos de votación y plantilla de la planilla de campo."""
from __future__ import annotations

import io
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import openpyxl
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator
from pymongo import UpdateMany, UpdateOne
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from .. import db as bd
from .. import modelo
from .. import acceso
from ..acceso import Quien, requiere
from ..agente import politica
from ..seguridad import obtener_db

r = APIRouter(prefix="/api", tags=["ajustes"])

_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_ELECCION = re.compile(r"^\d{4}-[a-z0-9-]{3,40}$")


# ───────────────────────────── Ajustes ─────────────────────────────

class Horario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semana: list[str] | Literal[False] | None = None
    sabado: list[str] | Literal[False] | None = None
    domingo: list[str] | Literal[False] | None = None

    @field_validator("semana", "sabado", "domingo")
    @classmethod
    def _franja(cls, v):
        if v in (None, False):
            return v
        if len(v) != 2 or not all(_HORA.match(x) for x in v) or v[0] >= v[1]:
            raise ValueError("La franja es [desde, hasta] en HH:MM, con desde antes que hasta")
        return v


class Aviso(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str | None = Field(None, min_length=1, max_length=40)
    responsable: str | None = Field(None, max_length=200)
    contacto: str | None = Field(None, max_length=200)
    canal_derechos: str | None = Field(None, max_length=200)
    texto: str | None = Field(None, max_length=8000)


class Presupuesto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planillero: int | None = Field(None, ge=10, le=100000)
    consultor: int | None = Field(None, ge=10, le=100000)


class Sesion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    horas_max: int | None = Field(None, ge=1, le=24)
    inactividad_min: int | None = Field(None, ge=5, le=600)
    max_por_usuario: int | None = Field(None, ge=1, le=10)


# El asistente (docs/agente.md). Son permisos (`acceso.AJUSTES_DE_PERMISOS`): solo los cambia el administrador. Los
# tipos son estrictos, a diferencia de los ajustes de arriba: un `"true"` o un `1` no deciden quién usa el asistente,
# ni un `true` cuántos días se guardan las conversaciones. El formulario manda booleanos y enteros; lo demás, 422.
# Los rangos son los mismos con que `agente.politica` lee lo guardado (una prueba lo comprueba).
RolAgente = Literal["admin", "coordinador", "planillero", "consultor"]
RETENCION_DIAS = (1, 365)
MENSAJES_DIARIOS = (1, 5000)


class Agente(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Lista vacía: el asistente queda apagado para todos, también para el administrador, sin tocar las variables
    roles: list[RolAgente] | None = Field(None, max_length=4)
    escritura: StrictBool | None = None
    mnemo_coordinadores: StrictBool | None = None
    retencion_dias: StrictInt | None = Field(None, ge=RETENCION_DIAS[0], le=RETENCION_DIAS[1])

    @field_validator("roles")
    @classmethod
    def _roles(cls, v):
        # Ordenada y sin repetidos, como el valor por defecto: `acceso.ajustes_de_permisos` compara listas por
        # igualdad, y el mismo conjunto en otro orden no es un cambio (ni le cuesta un 403 al coordinador)
        return None if v is None else sorted(set(v))


class MensajesAgente(BaseModel):
    """Mensajes al asistente por persona y día, por rol. Sin cero: para que un rol no lo use se lo quita de
    `agente.roles` (este tope es de gasto, no de acceso)."""
    model_config = ConfigDict(extra="forbid")
    admin: StrictInt | None = Field(None, ge=MENSAJES_DIARIOS[0], le=MENSAJES_DIARIOS[1])
    coordinador: StrictInt | None = Field(None, ge=MENSAJES_DIARIOS[0], le=MENSAJES_DIARIOS[1])
    planillero: StrictInt | None = Field(None, ge=MENSAJES_DIARIOS[0], le=MENSAJES_DIARIOS[1])
    consultor: StrictInt | None = Field(None, ge=MENSAJES_DIARIOS[0], le=MENSAJES_DIARIOS[1])


# La voz del asistente (docs/agente.md, «La voz clonada de Mnemo»). También es de permisos: la voz clonada es la de la
# cuenta de Mnemo del administrador y gasta sus créditos. Tipos estrictos, como `Agente`; las mismas reglas con que
# `agente.politica.ajustes_voz` lee lo guardado (una prueba lo comprueba). `cuenta` se acepta (el formulario puede
# reenviar lo que leyó) pero la pone el servidor: la huella de la cuenta de Mnemo conectada cuando cambia la voz
MOTORES_VOZ = ("navegador", "mnemo")
MAX_NOMBRE_VOZ = 60


class VozAgente(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motor: Literal["navegador", "mnemo"] | None = None
    # El id de la voz en Mnemo (de `GET /api/agente/voces`), o «» para ninguna
    voz: str | None = Field(None, max_length=100, pattern=r"^[A-Za-z0-9_.:-]*$")
    nombre: str | None = Field(None, max_length=200)
    cuenta: str | None = Field(None, max_length=64)
    roles: list[RolAgente] | None = Field(None, max_length=4)
    respuestas: StrictBool | None = None
    automatica: StrictBool | None = None

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, v):
        if v is None:
            return None
        limpio = politica.nombre_de_voz(v)
        if limpio is None:
            raise ValueError(f"El nombre de la voz es un renglón de hasta {MAX_NOMBRE_VOZ} caracteres")
        return limpio

    @field_validator("roles")
    @classmethod
    def _roles(cls, v):
        return None if v is None else sorted(set(v))


class PlanillasAgente(BaseModel):
    """Las fotos de planillas físicas en el asistente (docs/agente.md, «Planillas físicas por foto»): quién las sube y
    cuántas horas se guardan la foto y lo leído. Los mismos roles (`agente.politica.ROLES_PLANILLAS`: solo el
    administrador y los coordinadores, nunca planilleros ni consultores) y rangos con que `ajustes_planillas` lee lo
    guardado. `otros_formatos` se retiró (toda foto se describe y se transcribe toda hoja que liste personas): un
    formulario de antes que lo mande no recibe un 422; el valor se descarta sin validarlo y no se guarda."""
    model_config = ConfigDict(extra="forbid")
    roles: list[Literal["admin", "coordinador"]] | None = Field(None, max_length=2)
    retencion_horas: StrictInt | None = Field(None, ge=politica.RETENCION_HORAS[0], le=politica.RETENCION_HORAS[1])

    @model_validator(mode="before")
    @classmethod
    def _sin_otros_formatos(cls, v):
        if isinstance(v, dict) and "otros_formatos" in v:
            return {k: x for k, x in v.items() if k != "otros_formatos"}
        return v

    @field_validator("roles")
    @classmethod
    def _roles(cls, v):
        return None if v is None else sorted(set(v))


class McpAgente(BaseModel):
    """Los datos por MCP (docs/agente.md): quién crea claves con datos, si proponen cambios (que siempre se aprueban en
    el panel) y el tope de llamadas por clave y día. Los mismos rangos de `agente.politica.ajustes_mcp`."""
    model_config = ConfigDict(extra="forbid")
    roles: list[Literal["admin", "coordinador"]] | None = Field(None, max_length=2)
    escritura: StrictBool | None = None
    llamadas_diarias: StrictInt | None = Field(None, ge=politica.LLAMADAS_DIARIAS_MCP[0],
                                                le=politica.LLAMADAS_DIARIAS_MCP[1])
    personas_diarias: StrictInt | None = Field(None, ge=politica.PERSONAS_DIARIAS_MCP[0],
                                                le=politica.PERSONAS_DIARIAS_MCP[1])

    @field_validator("roles")
    @classmethod
    def _roles(cls, v):
        return None if v is None else sorted(set(v))


class PoliticosAgente(BaseModel):
    """Los datos políticos (tipo de persona, «Liderado por», listas, líderes con sus conteos, sus filtros y las fuentes
    políticas de importación) en el asistente (`asistente`) y por MCP (`mcp`): cada rol recibe solo lo que el panel ya
    le muestra. Booleanos estrictos, como `Agente`; la misma forma con que `agente.politica.ajustes_politicos` lee lo
    guardado."""
    model_config = ConfigDict(extra="forbid")
    asistente: StrictBool | None = None
    mcp: StrictBool | None = None


class AjustesIn(BaseModel):
    """PUT parcial: solo cambia lo enviado (también dentro de los objetos). La vigencia de la base solo se muestra."""
    model_config = ConfigDict(extra="forbid")
    contactar_pendientes: bool | None = None
    dias_entre_intentos: int | None = Field(None, ge=1, le=60)
    max_intentos_sin_exito: int | None = Field(None, ge=1, le=20)
    seguimiento_activo: bool | None = None
    dias_seguimiento: int | None = Field(None, ge=7, le=365)
    dias_reintento_dato: int | None = Field(None, ge=7, le=730)
    horario: Horario | None = None
    sensibles_activos: bool | None = None
    eleccion_vigente: str | None = None
    aviso_privacidad: Aviso | None = None
    compromiso_version: str | None = Field(None, min_length=1, max_length=40)
    presupuesto_diario: Presupuesto | None = None
    sesion: Sesion | None = None
    tope_cedulas_dictadas: int | None = Field(None, ge=0, le=500)
    enlace_consulta_puesto: str | None = Field(None, max_length=300)
    agente: Agente | None = None
    agente_mensajes_diarios: MensajesAgente | None = None
    agente_voz: VozAgente | None = None
    # La respuesta inmediata del asistente (docs/agente.md): de permisos (gasta del modelo) y estricta, como `agente`
    agente_adelanto: StrictBool | None = None
    agente_planillas: PlanillasAgente | None = None
    agente_mcp: McpAgente | None = None
    agente_politicos: PoliticosAgente | None = None

    @field_validator("eleccion_vigente")
    @classmethod
    def _eleccion(cls, v):
        if v is not None and not _ELECCION.match(v):
            raise ValueError("La elección se escribe como AAAA-nombre (por ejemplo 2027-territoriales)")
        return v

    @field_validator("enlace_consulta_puesto")
    @classmethod
    def _enlace(cls, v):
        if v and not re.match(r"^https://[^\s<>\"']+$", v):
            raise ValueError("El enlace debe empezar por https://")
        return v or None


# Ajustes que son permisos o límites de acceso (adenda del coordinador): solo los cambia quien tiene
# `permisos.modificar` (el administrador). El coordinador los ve en solo lectura. La lista y la regla son las de
# `acceso` (una sola fuente): presupuestos, sesiones, tope de cédulas dictadas, política de contacto, datos sensibles,
# versión del compromiso y el asistente.
AJUSTES_DE_PERMISOS = acceso.AJUSTES_DE_PERMISOS


def _cuenta_de_la_voz(db: Database, actual: dict, nueva: dict) -> str:
    """La `cuenta` de `agente_voz` que se guarda: la de siempre si la voz no cambia; si cambia, la huella de la cuenta
    de Mnemo conectada ahora (con la que se eligió); sin voz, «». Nunca la que mande el formulario."""
    if nueva.get("voz") == actual.get("voz"):
        return actual.get("cuenta") or ""
    if not nueva.get("voz"):
        return ""
    from ..agente import mnemo_conexion  # aquí y no arriba: lo demás de Ajustes no lo necesita
    return mnemo_conexion.huella_cuenta(db)


def _vigentes(db: Database) -> dict:
    """Los ajustes vigentes (`modelo.leer_ajustes`), con los del asistente como los aplica `agente.politica`: un valor
    guardado que no tiene la forma esperada (escrito a mano en la base, o por otra versión del panel) se ve y se trata
    como su valor por defecto. Así la pantalla muestra lo que de verdad rige, el coordinador no recibe un 403 por
    reenviar lo que ve, y el siguiente guardado deja limpio el objeto entero."""
    return politica.leer(db)[0]


def _vista_ajustes(db: Database, quien: Quien) -> dict:
    """Los ajustes vigentes y lo que la vista necesita para pintarlos: las elecciones con puestos, la versión de los
    catálogos, qué ajustes son permisos y si esta persona los cambia, y si el compromiso vigente deja fotografiar
    planillas físicas (`compromiso_permite_fotos`; si no, Ajustes ofrece la versión `compromiso_con_fotos`)."""
    vigentes = _vigentes(db)
    return {**vigentes, "elecciones": sorted(x for x in db.puestos.distinct("eleccion") if x),
            "catalogos_version": bd.catalogos_version(db),
            "ajustes_de_permisos": sorted(AJUSTES_DE_PERMISOS),
            "puede_modificar_permisos": quien.puede("permisos.modificar"),
            "compromiso_permite_fotos": politica.fotos_permitidas(vigentes),
            "compromiso_con_fotos": acceso.compromiso_con_fotos()}


def _acortar_conversaciones(db: Database, dias: int) -> int:
    """Lleva el plazo de retención nuevo, más corto, a las conversaciones del asistente que ya existen: ninguna dura
    más de `dias` desde su último mensaje. Cada turno fija la fecha de borrado (`expira`) con el plazo vigente, así que
    sin esto bajarlo solo valdría desde el próximo mensaje de cada conversación y una vieja seguiría guardada hasta su
    fecha anterior. Las que ya pasaron el plazo nuevo quedan vencidas y el índice TTL las borra (MongoDB lo revisa cada
    minuto). La conversación y sus mensajes comparten la fecha y se mueven juntos: una conversación con mensajes de
    menos no se podría volver a mandar al modelo. Solo acorta, nunca alarga. Devuelve cuántas conversaciones cambió."""
    from ..agente import conversaciones as conv_db  # aquí y no arriba: lo demás de Ajustes no lo necesita
    ahora = datetime.now(timezone.utc)
    plazo = timedelta(days=dias)
    convs, mensajes = [], []
    for c in db[conv_db.CONVERSACIONES].find({"expira": {"$gt": ahora}}, {"actualizada": 1, "creada": 1, "expira": 1}):
        base = next((x for x in (c.get("actualizada"), c.get("creada")) if isinstance(x, datetime)), ahora)
        nueva = base + plazo
        if nueva < c["expira"]:
            convs.append(UpdateOne({"_id": c["_id"]}, {"$set": {"expira": nueva}}))
            mensajes.append(UpdateMany({"conversacion": c["_id"]}, {"$set": {"expira": nueva}}))
    if convs:
        db[conv_db.CONVERSACIONES].bulk_write(convs, ordered=False)
        db[conv_db.MENSAJES].bulk_write(mensajes, ordered=False)
    return len(convs)


@r.get("/ajustes")
def ver_ajustes(db: Database = Depends(obtener_db), quien: Quien = Depends(requiere("ajustes.gestionar"))):
    return _vista_ajustes(db, quien)


@r.put("/ajustes")
def guardar_ajustes(body: AjustesIn, db: Database = Depends(obtener_db),
                    quien: Quien = Depends(requiere("ajustes.gestionar"))):
    actuales = _vigentes(db)
    datos = {}
    for k, v in body.model_dump(exclude_unset=True).items():
        if isinstance(v, dict):  # dentro de los objetos también es parcial
            datos[k] = {**actuales[k], **{kk: vv for kk, vv in v.items() if vv is not None}}
        elif v is not None:
            datos[k] = v
    if "agente_voz" in datos:
        voz = datos["agente_voz"]
        if not voz.get("voz") or (voz["voz"] != actuales["agente_voz"]["voz"] and body.agente_voz.nombre is None):
            voz["nombre"] = ""  # sin voz, ni su nombre; otra voz sin el suyo no se queda con el de la anterior
        voz["cuenta"] = _cuenta_de_la_voz(db, actuales["agente_voz"], voz)
    # Lo que no cambia el valor guardado no cuenta: el formulario del coordinador puede reenviar todo sin tocarlos
    datos = {k: v for k, v in datos.items() if v != actuales.get(k)}
    acceso.exigir_ajustes(quien, actuales, datos)
    if "eleccion_vigente" in datos and not db.puestos.find_one({"eleccion": datos["eleccion_vigente"]}, {"_id": 1}):
        raise HTTPException(422, "No hay puestos de esa elección: créelos antes de cambiar la elección vigente")
    if datos:
        db.meta.update_one({"_id": "ajustes"}, {"$set": datos}, upsert=True)
        detalle: dict = {"campos": sorted(datos)}
        dias = (datos.get("agente") or {}).get("retencion_dias")
        if dias is not None and dias < actuales["agente"]["retencion_dias"]:
            # Después de guardar: un turno que empiece ya renueva con el plazo nuevo
            detalle["conversaciones_acortadas"] = _acortar_conversaciones(db, dias)
        bd.subir_catalogos_version(db)
        bd.auditar(db, quien, "ajustes", None, None, detalle)
    return _vista_ajustes(db, quien)


# ───────────────────────────── Puestos de votación ─────────────────────────────

class Habilitados(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mujeres: int = Field(0, ge=0, le=1_000_000)
    hombres: int = Field(0, ge=0, le=1_000_000)


class PuestoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    eleccion: str | None = None
    codigo: str | None = Field(None, pattern=r"^\d{2}-\d{2}$")
    nombre: str | None = Field(None, min_length=3, max_length=120)
    alias: list[str] | None = Field(None, max_length=20)
    alias_ambiguos: list[str] | None = Field(None, max_length=20)
    area: Literal["cabecera", "rural"] | None = None
    lugar_id: int | None = None
    lat: float | None = Field(None, ge=6.3, le=7.5)
    lon: float | None = Field(None, ge=-74.6, le=-73.6)
    mesas: int | None = Field(None, ge=1, le=300)
    habilitados: Habilitados | None = None
    activo: bool | None = None

    @field_validator("eleccion")
    @classmethod
    def _eleccion(cls, v):
        if v is not None and not _ELECCION.match(v):
            raise ValueError("La elección se escribe como AAAA-nombre (por ejemplo 2027-territoriales)")
        return v

    @field_validator("alias", "alias_ambiguos")
    @classmethod
    def _alias(cls, v):
        return None if v is None else list(dict.fromkeys(a.strip().upper()[:120] for a in v if a and a.strip()))

    @model_validator(mode="after")
    def _punto(self):
        enviados = self.model_fields_set & {"lat", "lon"}
        if enviados and (enviados != {"lat", "lon"} or (self.lat is None) != (self.lon is None)):
            raise ValueError("Indique latitud y longitud juntas (o ninguna)")
        return self


def _puesto(p: dict, completo: bool = True) -> dict:
    if not completo:  # el consultor ve el código y el nombre
        return {"id": p["_id"], "codigo": p.get("codigo"), "nombre": p.get("nombre")}
    return {"id": p["_id"], **{k: v for k, v in p.items() if k != "_id"}}


@r.get("/puestos")
def puestos(eleccion: str | None = None, todos: int = 0, db: Database = Depends(obtener_db),
            quien: Quien = Depends(requiere("puestos.ver"))):
    """El catálogo de una elección (la vigente si no se dice). Con `todos=1`, quien gestiona los puestos recibe también
    los inactivos y, en cada uno, `personas`: cuántas fichas vigentes lo tienen (Ajustes lo muestra en «Habitantes»)."""
    eleccion = eleccion or modelo.leer_ajustes(db)["eleccion_vigente"]
    q: dict = {"eleccion": eleccion}
    gestiona = bool(todos and quien.puede("puestos.gestionar"))
    if not gestiona:
        q["activo"] = {"$ne": False}
    lista = [_puesto(p, quien.rol != "consultor") for p in db.puestos.find(q).sort("codigo", 1)]
    if gestiona and lista:
        uso = {x["_id"]: x["n"] for x in db.personas.aggregate([
            {"$match": {**bd.ACTIVA, "votacion.puesto_id": {"$in": [p["id"] for p in lista]}}},
            {"$group": {"_id": "$votacion.puesto_id", "n": {"$sum": 1}}}])}
        for p in lista:
            p["personas"] = uso.get(p["id"], 0)
    return lista


def _validar_lugar(db: Database, lid: int | None) -> None:
    if lid is not None and not db.lugares.find_one({"_id": lid}, {"_id": 1}):
        raise HTTPException(422, "Ese barrio o vereda no existe")


@r.post("/puestos", status_code=201)
def crear_puesto(body: PuestoIn, db: Database = Depends(obtener_db),
                 quien: Quien = Depends(requiere("puestos.gestionar"))):
    if not body.codigo or not body.nombre or not body.mesas:
        raise HTTPException(422, "Código (00-00), nombre y número de mesas son obligatorios")
    _validar_lugar(db, body.lugar_id)
    hab = (body.habilitados or Habilitados()).model_dump()
    doc = {"_id": bd.siguiente_id(db, "puestos"), "eleccion": body.eleccion or modelo.leer_ajustes(db)["eleccion_vigente"],
           "divipole": None, "zona": body.codigo[:2], "codigo": body.codigo, "nombre": body.nombre.strip().upper(),
           "alias": body.alias or [], "alias_ambiguos": body.alias_ambiguos or [], "area": body.area or "rural",
           "lugar_id": body.lugar_id, "lat": body.lat, "lon": body.lon,
           "coord_fuente": "manual" if body.lat is not None else None, "coord_dudosa": False, "mesas": body.mesas,
           "habilitados": {**hab, "total": hab["mujeres"] + hab["hombres"]},
           "activo": body.activo if body.activo is not None else True, "fuente": "panel", "verificado": False,
           "editado": True, "creado_en": bd.ahora()}
    try:
        db.puestos.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, "Ya hay un puesto con ese código en esa elección")
    bd.subir_catalogos_version(db)
    bd.auditar(db, quien, "crear_puesto", "puesto", doc["_id"], {"codigo": doc["codigo"], "eleccion": doc["eleccion"]})
    return _puesto(doc)


UNICO_PUESTO = {"mensaje": "Es el único puesto activo de la elección vigente: cree o active otro primero",
                "codigo": "unico_puesto"}


def _otro_activo(db: Database, eleccion: str, puesto_id: int) -> bool:
    """¿La elección tiene otro puesto activo? (uno que se está borrando ya está inactivo)."""
    return db.puestos.count_documents({"eleccion": eleccion, "activo": {"$ne": False}, "_id": {"$ne": puesto_id}},
                                      limit=1) > 0


@r.patch("/puestos/{puesto_id}")
def editar_puesto(puesto_id: int, body: PuestoIn, db: Database = Depends(obtener_db),
                  quien: Quien = Depends(requiere("puestos.gestionar"))):
    antes = db.puestos.find_one({"_id": puesto_id})
    if antes is None:
        raise HTTPException(404, "No existe")
    datos = body.model_dump(exclude_unset=True)
    # El último puesto activo de la elección vigente no se desactiva ni se pasa a otra elección
    vigente = modelo.leer_ajustes(db)["eleccion_vigente"]
    if (antes.get("eleccion") == vigente and antes.get("activo") is not False
            and (datos.get("activo") is False or datos.get("eleccion") not in (None, vigente))
            and not _otro_activo(db, vigente, puesto_id)):
        raise HTTPException(409, UNICO_PUESTO)
    if "lugar_id" in datos:
        _validar_lugar(db, datos["lugar_id"])
    if "nombre" in datos and datos["nombre"]:
        datos["nombre"] = datos["nombre"].strip().upper()
    if "codigo" in datos and datos["codigo"]:
        datos["zona"] = datos["codigo"][:2]
    if "habilitados" in datos and datos["habilitados"] is not None:
        h = datos["habilitados"]
        datos["habilitados"] = {**h, "total": h["mujeres"] + h["hombres"]}
    if "lat" in datos:
        datos["coord_fuente"] = "manual" if datos["lat"] is not None else None
        datos["coord_dudosa"] = False
    datos = {k: v for k, v in datos.items() if v is not None or k in ("lugar_id", "lat", "lon", "coord_fuente")}
    detalle: dict = {"campos": sorted(datos)}
    if datos:
        try:
            db.puestos.update_one({"_id": puesto_id}, {"$set": {**datos, "editado": True}})
        except DuplicateKeyError:
            raise HTTPException(409, "Ya hay un puesto con ese código en esa elección")
        if datos.get("nombre") and datos["nombre"] != antes.get("nombre"):
            # Las fichas guardan una copia del nombre (`votacion.puesto_nombre` y `puesto_votacion`): el nombre nuevo
            # llega a Habitantes, la ficha y la exportación
            detalle["personas"] = db.personas.update_many(
                {"votacion.puesto_id": puesto_id},
                [{"$set": {"votacion.puesto_nombre": {"$literal": datos["nombre"]}}}, modelo.ETAPA_DERIVAR_VOTACION],
            ).modified_count
        bd.subir_catalogos_version(db)
        bd.auditar(db, quien, "editar_puesto", "puesto", puesto_id, detalle)
    salida = _puesto(db.puestos.find_one({"_id": puesto_id}))
    if "mesas" in datos:
        # Bajar las mesas no cambia ninguna ficha: se dice cuántas quedaron con una mesa mayor, para revisarlas
        salida["mesas_fuera_de_rango"] = db.personas.count_documents(
            {**bd.ACTIVA, "votacion.puesto_id": puesto_id, "votacion.mesa": {"$gt": datos["mesas"]}})
    return salida


def _etapas_reasignar(destino: dict) -> list[dict]:
    """Pasa las fichas al puesto `destino`. Una mesa mayor que las del destino deja de ser un número: queda como texto
    y la votación «por confirmar», como al escribirla fuera de rango."""
    fuera = {"$and": [{"$isNumber": "$votacion.mesa"},
                      {"$gt": ["$votacion.mesa", destino.get("mesas") or modelo.MESAS_SIN_CATALOGO]}]}
    return [{"$set": {"votacion": {"$mergeObjects": ["$votacion", {
        "puesto_id": {"$literal": destino["_id"]}, "puesto_nombre": {"$literal": destino.get("nombre")},
        "puesto_texto": None,
        "mesa": {"$cond": [fuera, None, "$votacion.mesa"]},
        "mesa_texto": {"$cond": [fuera, {"$toString": "$votacion.mesa"}, "$votacion.mesa_texto"]},
        "estado": {"$cond": [fuera, "por_confirmar", "$votacion.estado"]},
    }]}}}, modelo.ETAPA_DERIVAR_VOTACION]


def _etapas_soltar(puesto: dict) -> list[dict]:
    """Deja las fichas sin puesto del catálogo: el nombre del borrado queda como texto, «por confirmar»."""
    return [{"$set": {"votacion": {"$mergeObjects": ["$votacion", {
        "puesto_id": None, "puesto_nombre": None, "puesto_texto": {"$literal": puesto.get("nombre")},
        "estado": "por_confirmar"}]}}}, modelo.ETAPA_DERIVAR_VOTACION]


@r.delete("/puestos/{puesto_id}")
def borrar_puesto(puesto_id: int, reasignar_a: int | None = None, soltar: int = 0, db: Database = Depends(obtener_db),
                  quien: Quien = Depends(requiere("puestos.gestionar"))):
    """Borra un puesto. Las fichas que lo tienen pasan a otro puesto de la misma elección (`reasignar_a`) o quedan sin
    puesto, con su nombre como texto y «por confirmar» (`soltar=1`). Sin una de las dos, si hay fichas vigentes, 409
    con cuántas; las unidas o suprimidas, que guardan la referencia, se sueltan sin preguntar. El último puesto activo
    de la elección vigente no se borra (sin puestos, nada se reconocería). Toma el turno de la importación, que usa el
    catálogo que leyó al empezar: con una importación en curso, 409 `importando`."""
    p = db.puestos.find_one({"_id": puesto_id})
    if p is None:
        raise HTTPException(404, "No existe")
    vigente = modelo.leer_ajustes(db)["eleccion_vigente"]
    ultimo = p.get("eleccion") == vigente and p.get("activo") is not False  # cuenta en la regla del único activo
    if ultimo and not _otro_activo(db, vigente, puesto_id):
        raise HTTPException(409, UNICO_PUESTO)
    filtro = {"votacion.puesto_id": puesto_id}
    destino = None
    if reasignar_a is not None:
        destino = db.puestos.find_one({"_id": reasignar_a, "borrando": {"$ne": True}})
        if destino is None or reasignar_a == puesto_id or destino.get("eleccion") != p.get("eleccion"):
            raise HTTPException(422, "Elija otro puesto de la misma elección")
    n = db.personas.count_documents({**filtro, **bd.ACTIVA})
    if n and destino is None and not soltar:
        raise HTTPException(409, {"mensaje": f"Hay {n} {'habitante' if n == 1 else 'habitantes'} con este puesto: "
                                             "elija si pasan a otro puesto o quedan sin puesto",
                                  "codigo": "puesto_con_personas", "personas": n})
    dueño = uuid.uuid4().hex
    if not bd.tomar_turno(db, "importando", dueño, 2):
        raise HTTPException(409, {"mensaje": "Hay una importación o una unión en lote en curso. Intente de nuevo "
                                             "cuando termine.", "codigo": "importando"})
    try:
        # Primero se marca (inactivo y `borrando`): deja de reconocerse, de elegirse en una ficha y de servir de destino
        if db.puestos.update_one({"_id": puesto_id}, {"$set": {"activo": False, "borrando": True}}).matched_count == 0:
            raise HTTPException(404, "No existe")
        # Con la marca puesta se vuelve a mirar, por otro borrado a la vez: si ya no queda otro puesto activo o el
        # destino se está borrando, se quita la marca y no se borra
        choque = None
        if ultimo and not _otro_activo(db, vigente, puesto_id):
            choque = HTTPException(409, UNICO_PUESTO)
        elif destino and not db.puestos.count_documents({"_id": destino["_id"], "borrando": {"$ne": True}}, limit=1):
            choque = HTTPException(422, "Elija otro puesto de la misma elección")
        if choque:
            db.puestos.update_one({"_id": puesto_id}, {"$set": {"activo": p.get("activo") is not False},
                                                       "$unset": {"borrando": ""}})
            raise choque
        etapas = _etapas_reasignar(destino) if destino else _etapas_soltar(p)
        ids = db.personas.distinct("_id", filtro)
        # Las que quedarán con la mesa «por confirmar» (mayor que las mesas del destino), antes de moverlas
        mesa_fuera = db.personas.count_documents(
            {**filtro, "votacion.mesa": {"$gt": destino.get("mesas") or modelo.MESAS_SIN_CATALOGO}}) if destino and ids else 0
        if ids:
            db.personas.update_many(filtro, etapas)
        db.puestos.delete_one({"_id": puesto_id})
        # Una ficha que tomó el puesto mientras tanto corre la misma suerte: ninguna queda apuntando a un puesto borrado
        tarde = db.personas.distinct("_id", filtro)
        if tarde:
            db.personas.update_many(filtro, etapas)
    finally:
        bd.soltar_turno(db, "importando", dueño)
    ids = [*ids, *tarde]
    if ids:
        bd.recalcular_completitud(db, ids)  # sin puesto del catálogo, o sin mesa válida, cuenta menos
    bd.subir_catalogos_version(db)
    bd.auditar(db, quien, "borrar_puesto", "puesto", puesto_id,
               {"codigo": p.get("codigo"), "eleccion": p.get("eleccion"), "personas": len(ids),
                "reasignadas_a": destino["_id"] if destino else None})
    return {"ok": True, "personas": len(ids), "reasignadas_a": destino["_id"] if destino else None,
            "mesas_fuera_de_rango": mesa_fuera}


# ───────────────────────────── Plantilla de la planilla de campo ─────────────────────────────

COLUMNAS_PLANILLA = [
    "Cédula", "Repita la cédula", "Tipo de documento", "Nombre completo", "Celular", "Otro teléfono", "Sexo",
    "Fecha de nacimiento", "Edad", "Dirección", "Barrio o vereda", "Puesto de votación", "Mesa", "Autorización de datos",
    "Medio de la autorización", "Canales autorizados", "Mayor de 18", "Planillero (usuario)", "Fecha", "Observaciones",
]
FILAS_PLANTILLA = 500


def _lista(ws, col: str, valores: list[str] | str, error: bool = True) -> None:
    formula = valores if isinstance(valores, str) else '"' + ",".join(valores) + '"'
    dv = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=error,
                        errorTitle="Valor no válido", error="Elija un valor de la lista")
    dv.add(f"{col}2:{col}{FILAS_PLANTILLA + 1}")
    ws.add_data_validation(dv)


def plantilla_planilla(db: Database) -> bytes:
    """La planilla de campo: hoja «Planilla» (encabezados en la fila 1 y listas desplegables), «Puestos» con el
    catálogo vigente y «Aviso» con el aviso de privacidad vigente para imprimir. Se puede volver a importar."""
    ajustes = modelo.leer_ajustes(db)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Planilla"
    ws.append(COLUMNAS_PLANILLA)
    for i, celda in enumerate(ws[1], 1):
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F4E79")
        celda.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[celda.column_letter].width = 22 if i in (4, 10, 12, 20) else 15
    ws.freeze_panes = "A2"
    for col in ("A", "B", "E", "F"):  # la cédula y los teléfonos como texto: Excel no les quita ceros ni los redondea
        for fila in range(2, FILAS_PLANTILLA + 2):
            ws[f"{col}{fila}"].number_format = "@"
    for fila in range(2, FILAS_PLANTILLA + 2):
        ws[f"H{fila}"].number_format = ws[f"S{fila}"].number_format = "DD/MM/YYYY"
    puestos = bd.puestos_vigentes(db, ajustes["eleccion_vigente"])
    _lista(ws, "C", list(modelo.TIPOS_DOCUMENTO))
    _lista(ws, "G", list(modelo.SEXOS.values()))
    _lista(ws, "L", f"Puestos!$B$2:$B${max(2, len(puestos) + 1)}", error=False)
    _lista(ws, "N", [modelo.ESTADOS_AUTORIZACION[k] for k in ("si", "no")])
    _lista(ws, "O", [modelo.MEDIOS_AUTORIZACION[k] for k in modelo.MEDIOS_POR_ROL["planillero"]])
    # Varios canales se escriben separados por coma: la lista ayuda con uno y acepta más
    _lista(ws, "P", list(modelo.CANALES_AUTORIZACION.values()), error=False)
    _lista(ws, "Q", ["Sí", "No"])
    hp = wb.create_sheet("Puestos")
    hp.append(["Código", "Puesto de votación", "Mesas", "Zona"])
    for p in puestos:
        hp.append([p.get("codigo"), p.get("nombre"), p.get("mesas"), p.get("area")])
    hp.column_dimensions["B"].width = 44
    av = wb.create_sheet("Aviso")
    aviso = ajustes.get("aviso_privacidad") or {}
    for fila in (["Aviso de privacidad", f"Versión {aviso.get('version') or ''}"],
                 ["Responsable", aviso.get("responsable") or ""], ["Contacto", aviso.get("contacto") or ""],
                 ["Canal para ejercer sus derechos", aviso.get("canal_derechos") or ""], [],
                 [aviso.get("texto") or "El administrador debe completar el texto del aviso en Ajustes."]):
        av.append(fila)
    av.column_dimensions["A"].width = 40
    av.column_dimensions["B"].width = 80
    av["A6"].alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@r.get("/plantillas/planilla.xlsx")
def plantilla(db: Database = Depends(obtener_db), quien: Quien = Depends(requiere("plantillas"))):
    datos = plantilla_planilla(db)
    bd.auditar(db, quien, "descargar_plantilla")
    return StreamingResponse(iter([datos]),
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="planilla-de-campo.xlsx"'})
