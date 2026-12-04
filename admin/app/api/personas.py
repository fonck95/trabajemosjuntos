"""Directorio de habitantes: búsqueda, ficha, alta, edición, teléfonos, autorización, seguimiento, notas, ubicación,
fusión y supresión.

* Toda respuesta con una ficha o filas pasa por `proyeccion` (campos permitidos por rol) y queda en `lecturas`.
* Toda escritura es parcial y condicional: un solo `update_one` con un pipeline sobre `{_id, **ACTIVA}` (409 si la
  ficha se unió o se suprimió), con `base` como comparación por campo (409 `cambiada`). Nunca se reescribe la ficha.
* Toda escritura sobre una persona pasa por `exigir_tratable` (3.9): a quien no autorizó, P y C no lo tratan.
* P: alcance obligatorio en Habitantes, búsqueda y ficha libres (con presupuesto), no cambia una cédula existente, no
  vacía campos, no ve ni toca lo sensible. El tipo de persona solo lo suma, nunca lo quita, y solo en las personas de
  su zona o que registró (`proyeccion.tipo_visible`; al registrar, siempre). C: solo busca por nombre (o por un número
  completo) y trabaja dentro de su alcance (3.6).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from pymongo import ASCENDING, DESCENDING, UpdateOne
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from rapidfuzz import fuzz

from .. import acceso, modelo, proyeccion
from .. import db as bd
from ..acceso import Quien, requiere
from ..pipeline import texto as tx
from ..pipeline.cruce import ComparadorNombres
from ..pipeline.importar import georreferenciar
from ..seguridad import obtener_db
from .filtros import Filtros, consulta, exigir_alcance_consultor, filtro, filtros_query, ultimos_cambios

r = APIRouter(prefix="/api", tags=["personas"])

ORDENES = {
    # Siempre termina en _id: con empates (misma completitud, mismo segundo) las páginas no repiten ni saltan fichas
    "nombre": [("nombre_norm", ASCENDING), ("_id", ASCENDING)],
    "completitud": [("completitud", DESCENDING), ("nombre_norm", ASCENDING), ("_id", ASCENDING)],
    "-completitud": [("completitud", ASCENDING), ("nombre_norm", ASCENDING), ("_id", ASCENDING)],
    "reciente": [("actualizado_en", DESCENDING), ("_id", DESCENDING)],
    # Las registradas más recientes primero (la barra «Registradas y modificadas» de Habitantes)
    "creado": [("creado_en", DESCENDING), ("_id", DESCENDING)],
    "contacto": [("ultimo_contacto", DESCENDING), ("nombre_norm", ASCENDING), ("_id", ASCENDING)],
    # 4.6: los nulos van primero en un orden ascendente
    "por_llamar": [("abordaje.ultimo_ts", ASCENDING), ("completitud", DESCENDING), ("_id", ASCENDING)],
    "abordaje_reciente": [("abordaje.ultimo_ts", DESCENDING), ("_id", DESCENDING)],
    "lugar": [("lugar_id", ASCENDING), ("direccion_norm", ASCENDING), ("_id", ASCENDING)],
}
SIN_PERMISO = {"mensaje": "Su rol no permite esta acción", "codigo": "permiso"}
NO_ACTIVA = "La ficha se unió o se suprimió"


def _lit(v: Any) -> dict:
    return {"$literal": v}


def mapa_lugares(db: Database) -> dict[int, dict]:
    return {l["_id"]: l for l in db.lugares.find({}, {"nombre": 1, "tipo": 1, "zona": 1})}


def _prohibido(mensaje: str | None = None, **extra) -> HTTPException:
    return HTTPException(403, {**SIN_PERMISO, **({"mensaje": mensaje} if mensaje else {}), **extra})


def _es_consultor(quien: Quien) -> bool:
    return not quien.administra and quien.rol == "consultor"


def _es_planillero(quien: Quien) -> bool:
    return not quien.administra and quien.rol == "planillero"


def autor(quien: Quien) -> dict:
    return {"uid": quien.uid, "usuario": quien.usuario, "rol": quien.rol}


def ficha_respuesta(db: Database, quien: Quien, pid: int, avisos: list[str] | None = None) -> dict:
    """La ficha del rol después de una escritura (cuenta como lectura) con los avisos de la operación."""
    f = proyeccion.ficha_para(db, quien, pid)
    if avisos and "avisos" in f:
        f["avisos"] = list(dict.fromkeys([*avisos, *f["avisos"]]))
    return f


def _idempotente(db: Database, quien: Quien, request: Request):
    return acceso.idempotencia_previa(db, quien, request)


def _guardar_idem(db: Database, quien: Quien, request: Request, codigo: int, cuerpo: Any, pid: int | None) -> Any:
    acceso.idempotencia_guardar(db, quien, request, codigo, cuerpo, persona_id=pid)
    return cuerpo


def georreferenciar_y_punto(db: Database, ids: list[int]) -> None:
    """Ubica y deja `punto` al día (con `modelo.punto`, igual que la migración y la importación)."""
    georreferenciar(db, ids)
    ops = [UpdateOne({"_id": p["_id"]}, {"$set": {"punto": modelo.punto(p.get("lat"), p.get("lon"))}})
           for p in db.personas.find({"_id": {"$in": ids}}, {"lat": 1, "lon": 1, "punto": 1})
           if p.get("punto") != modelo.punto(p.get("lat"), p.get("lon"))]
    if ops:
        db.personas.bulk_write(ops, ordered=False)


# ───────────────────────────── Habitantes y búsqueda ─────────────────────────────

@r.get("/personas")
def listar(f: Filtros = Depends(filtros_query), orden: str = "nombre", pagina: int = 1, por_pagina: int = 50,
           estricta: int = 0, db: Database = Depends(obtener_db),
           quien: Quien = Depends(requiere("personas.listar", limitar=True))):
    f._estricta = bool(estricta)  # el asistente: `q` solo por el nombre o por un número entero (`filtros.q_estricta`)
    q = consulta(db, quien, f, con_alcance=True)  # vedados (403) y alcance obligatorio para P
    por_pagina = max(10, min(por_pagina, 200))
    pagina = max(1, min(pagina, 10_000))
    total = db.personas.count_documents(q)
    docs = list(db.personas.find(q, proyeccion.CAMPOS_PARA_FILA).sort(ORDENES.get(orden, ORDENES["nombre"]))
                .skip((pagina - 1) * por_pagina).limit(por_pagina))
    acceso.registrar_lecturas(db, quien, [p["_id"] for p in docs])
    ctx = proyeccion.contexto(db)
    proyeccion.cargar_lideres(db, ctx, docs, quien)  # «Liderado por» de cada fila (A y K)
    proyeccion.cargar_autores(db, ctx, docs, quien)  # quién capturó la planilla de cada fila (A y K)
    filas = proyeccion.filas_para(quien, [proyeccion.fila_completa(p, ctx) for p in docs])
    if f._cambio is not None and quien.administra:
        # Con «registradas y modificadas», cada fila dice por qué está: su último cambio en esas fechas (A y K)
        cambios = ultimos_cambios(db, docs, *f._cambio, f.cambio_por)
        for fila in filas:
            fila["cambio"] = cambios.get(fila["id"])
    return {"total": total, "pagina": pagina, "por_pagina": por_pagina, "filas": filas}


def _buscar_consultor(db: Database, quien: Quien, q: str, estricta: bool = False) -> list[dict]:
    """Búsqueda del consultor (3.6): solo por nombre (3 letras o más, 10 resultados y campos reducidos); con dígitos,
    422, salvo un número completo de 10 dígitos (llamada entrante: coincidencia exacta, 3 resultados, auditada). Con
    `estricta` (el asistente), el número nunca trae a quien no autorizó: diría que ese número es suyo."""
    digitos = re.sub(r"\D", "", q)
    if digitos:
        if len(digitos) != 10 or re.sub(r"[\d\s+()-]", "", q):
            raise HTTPException(422, "Busque por nombre, o por el número completo de 10 dígitos")
        tratable = {"consentimiento": {"$ne": "no"}} if estricta else {}
        docs = list(db.personas.find({**bd.ACTIVA, **tratable, "$or": [
            {"telefonos.numero": digitos}, {"telefono": digitos}, {"telefono2": digitos}]},
            proyeccion.CAMPOS_PARA_FILA).limit(3))
        bd.auditar(db, quien, "buscar_telefono", None, None, {"resultados": len(docs)})
    else:
        toks = [t for t in tx.limpiar(q).split() if re.sub(r"[^A-Z]", "", t)][:6]
        if len("".join(toks)) < 3:
            return []
        cond = [{"nombre_norm": {"$regex": re.escape(re.sub(r"[^A-Z]", "", t))}} for t in toks]
        docs = list(db.personas.find({"$and": [dict(bd.ACTIVA), *cond]}, proyeccion.CAMPOS_PARA_FILA)
                    .sort([("nombre_norm", ASCENDING), ("_id", ASCENDING)]).limit(10))
    acceso.registrar_lecturas(db, quien, [p["_id"] for p in docs])
    ctx = proyeccion.contexto(db)
    return proyeccion.filas_para(quien, [proyeccion.fila_completa(p, ctx) for p in docs])


@r.get("/buscar")
def buscar(q: str = Query(..., max_length=120), estricta: int = 0, db: Database = Depends(obtener_db),
           quien: Quien = Depends(requiere("personas.buscar", limitar=True))):
    """Autocompletar rápido (registro de asistentes, alta, llamada entrante). P busca en toda la base. `estricta`: la
    búsqueda del asistente (`filtros.q_estricta`)."""
    if _es_consultor(quien):
        return _buscar_consultor(db, quien, q, bool(estricta))
    if len(q.strip()) < 2:
        return []
    inicio = tx.limpiar(q)
    f = Filtros(q=q)
    f._estricta = bool(estricta)
    docs = list(db.personas.find(filtro(f), proyeccion.CAMPOS_PARA_FILA).limit(60))
    if estricta:  # por nombre: el puesto de quien no autorizó entre las más completas diría cuán completa está la suya
        docs.sort(key=lambda p: (not (p.get("nombre_norm") or "").startswith(inicio), p.get("nombre_norm") or "",
                                 p["_id"]))
    else:
        docs.sort(key=lambda p: (not (p.get("nombre_norm") or "").startswith(inicio), -p.get("completitud", 0)))
    docs = docs[:12]
    acceso.registrar_lecturas(db, quien, [p["_id"] for p in docs])
    ctx = proyeccion.contexto(db)
    return proyeccion.filas_para(quien, [proyeccion.fila_completa(p, ctx) for p in docs])


# ───────────────────────────── Ficha ─────────────────────────────

def exigir_ficha_consultor(db: Database, p: dict, quien: Quien) -> None:
    """C: la persona debe estar en su alcance (tomada o con un acercamiento suyo reciente) y no ser menor."""
    if not _es_consultor(quien):
        return
    exigir_alcance_consultor(db, p, quien)
    if modelo.es_menor(p):
        raise HTTPException(409, {"mensaje": "No se contacta a menores de edad", "codigo": "no_contactable",
                                  "motivo": "menor"})


CAMPOS_RESUMEN = ("id", "nombre", "lugar_nombre", "zona", "geo_precision", "completitud", "consentimiento", "abordaje",
                  "rango_edad", "sexo", "telefono", "votacion")


# Va antes de /personas/{pid}: si no, «actividad» se leería como el id de una ficha
@r.get("/personas/actividad")
def actividad_fichas(request: Request, desde: str | None = Query(None, max_length=10),
                     hasta: str | None = Query(None, max_length=10), db: Database = Depends(obtener_db),
                     _: Quien = Depends(requiere("usuarios.gestionar"))):
    """Registradas y modificadas (A y K): cuántas fichas se registraron y cuántas se modificaron hoy, ayer y en los
    últimos 7 y 30 días, la serie de los últimos 14 días y, del periodo `desde`–`hasta` (por defecto, hoy), quién lo
    hizo. Cada cifra es el total de Habitantes con el filtro `cambio_*` correspondiente (`app/actividad.py`). Es la
    actividad del equipo: pide el mismo permiso que los indicadores de Usuarios."""
    from .. import actividad
    return actividad.resumen(db, desde, hasta, admin=request.app.state.cfg.usuario)


@r.get("/personas/{pid}")
def ver(pid: int, resumen: int = 0, db: Database = Depends(obtener_db),
        quien: Quien = Depends(requiere("personas.ver"))):
    if resumen and not quien.puede("mapa.ver"):
        raise _prohibido("El resumen del mapa es solo para el administrador")
    p = proyeccion.cargar(db, pid)
    exigir_ficha_consultor(db, p, quien)
    f = proyeccion.ficha_para(db, quien, pid)
    if resumen:
        return {k: f.get(k) for k in CAMPOS_RESUMEN}
    return f


@r.get("/personas/{pid}/autorizaciones")
def autorizaciones(pid: int, db: Database = Depends(obtener_db), quien: Quien = Depends(requiere("admin"))):
    proyeccion.cargar(db, pid)
    return [{"id": e["_id"], **{k: e.get(k) for k in (*proyeccion.CAMPOS_AUTORIZACION, "evidencia_sha256",
                                                        "evidencia_fila", "texto_version", "clave_migracion")}}
            for e in db.autorizaciones.find({"persona_id": pid}).sort([("ts", DESCENDING), ("_id", DESCENDING)])]


@r.get("/personas/{pid}/sensibles")
def sensibles(pid: int, db: Database = Depends(obtener_db), quien: Quien = Depends(requiere("admin"))):
    """Los valores sensibles: solo A (y K), con un clic que queda auditado sin los valores."""
    p = proyeccion.cargar(db, pid)
    valores = {c: v for c, v in (p.get("sensibles") or {}).items() if c in modelo.SENSIBLES and v not in (None, "")}
    bd.auditar(db, quien, "ver_sensibles", "persona", pid, {"categorias": sorted(valores)})
    return {"sensibles": valores, "autorizados": list(p.get("sensibles_autorizados") or [])}


# ───────────────────────────── Validación de la entrada ─────────────────────────────

def fecha_iso(v: str | None) -> str | None:
    """Valida una fecha AAAA-MM-DD que además exista (1985-02-30 no). La usan las fichas y las reuniones."""
    if v:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            raise ValueError("Use el formato AAAA-MM-DD")
        try:
            date.fromisoformat(v)
        except ValueError:
            raise ValueError(f"Fecha inexistente: {v}") from None
    return v


TIPOS_DOC = Literal["CC", "TI", "CE", "PPT", "PEP", "PA"]


class PersonaIn(BaseModel):
    nombre: str | None = Field(None, max_length=160)
    cedula: str | None = Field(None, max_length=20)
    tipo_documento: TIPOS_DOC | None = None
    cedula_verificada: bool | None = None
    motivo_cambio_cedula: str | None = Field(None, max_length=300)
    sexo: Literal["F", "M", "N", ""] | None = None
    edad: int | None = Field(None, ge=0, le=120)
    fecha_nacimiento: str | None = Field(None, max_length=10)
    estado_civil: str | None = Field(None, max_length=60)
    nivel_educativo: str | None = Field(None, max_length=60)
    situacion_laboral: str | None = Field(None, max_length=60)
    ocupacion: str | None = Field(None, max_length=120)
    perfil_profesional: str | None = Field(None, max_length=160)
    personas_hogar: int | None = Field(None, ge=0, le=40)
    jefe_hogar: bool | None = None
    tenencia_vivienda: str | None = Field(None, max_length=60)
    estrato: int | None = Field(None, ge=0, le=6)
    regimen_salud: str | None = Field(None, max_length=60)
    telefono: str | None = Field(None, max_length=60)
    telefono2: str | None = Field(None, max_length=60)
    correo: str | None = Field(None, max_length=120)
    direccion: str | None = Field(None, max_length=240)
    lugar_id: int | None = None
    puesto_id: int | None = None
    puesto_texto: str | None = Field(None, max_length=160)
    puesto_votacion: str | None = Field(None, max_length=160)  # el de siempre (A): se reconoce contra el catálogo
    mesa: str | int | None = Field(None)
    # A y K al escribir la mesa a mano en un formulario: de 1 a 999 aunque el puesto tenga menos. Sin esta marca (el
    # asistente, las planillas por foto) rige el tope del puesto y una mesa mayor queda «por confirmar»
    mesa_libre: bool | None = None
    donde: Literal["yondo", "otro_municipio", "no_inscrito"] | None = None
    municipio: str | None = Field(None, max_length=80)
    votacion_verificada: bool | None = None
    # Tipo de persona (modelo.TIPOS_PERSONA). A y K lo marcan y lo quitan; P (`personas.tipo`) solo lo marca, y en
    # una ficha existente solo si es de su zona o la registró (`exigir_tipos_de_p`)
    lider: bool | None = None
    votante: bool | None = None
    concejal: bool | None = None
    consentimiento: Literal["si", "no", "pendiente"] | None = None
    consentimiento_fecha: str | None = Field(None, max_length=10)
    consentimiento_medio: str | None = Field(None, max_length=40)
    consentimiento_canales: list[str] | None = Field(None, max_length=10)
    evidencia: str | None = Field(None, max_length=500)
    mayor_declarado: bool | None = None
    sensibles: dict[str, str | None] | None = None
    observaciones: str | None = Field(None, max_length=4000)
    etiquetas: list[int] | None = Field(None, max_length=200)
    etiquetas_base: list[int] | None = Field(None, max_length=200)
    extra: dict[str, Any] | None = None
    base: dict[str, Any] | None = None
    # A y K: usar la cédula de alguien que pidió la supresión; la misma petición registra que el titular volvió a
    # autorizar (`consentimiento: "si"`), como en el alta
    forzar_suprimida: bool | None = None
    # A y K: tomar la cédula que otra ficha tiene como anterior porque es otra persona (sin esto, 409
    # `cedula_anterior_de_otra`: pueden ser la misma y unirse). El asistente nunca lo manda
    tomar_anterior: bool | None = None

    @field_validator("fecha_nacimiento", "consentimiento_fecha")
    @classmethod
    def _fecha(cls, v):
        return fecha_iso(v) or None

    @field_validator("mesa")
    @classmethod
    def _mesa(cls, v):
        if isinstance(v, str) and len(v) > 40:
            raise ValueError("La mesa es muy larga")
        return v


# Campos simples (un valor de primer nivel) y su clave canónica para la auditoría y los indicadores
SIMPLES = ("nombre", "sexo", "edad", "fecha_nacimiento", "estado_civil", "nivel_educativo", "situacion_laboral",
           "ocupacion", "perfil_profesional", "personas_hogar", "jefe_hogar", "tenencia_vivienda", "estrato",
           "regimen_salud", "correo", "direccion", "observaciones", *modelo.TIPOS_PERSONA, "cedula_verificada")
CATALOGOS = {"estado_civil": modelo.ESTADOS_CIVILES, "nivel_educativo": modelo.NIVELES,
             "situacion_laboral": modelo.SITUACIONES_LABORALES, "tenencia_vivienda": modelo.TENENCIAS,
             "regimen_salud": modelo.REGIMENES_SALUD}
CANONICO = {"fecha_nacimiento": "edad", "lugar_id": "lugar", "telefono": "telefono", "telefono2": "telefono",
            "puesto_id": "puesto", "puesto_texto": "puesto", "puesto_votacion": "puesto", "donde": "puesto",
            "municipio": "puesto", "votacion_verificada": "puesto", "consentimiento": "autorizacion",
            "consentimiento_fecha": "autorizacion", "tipo_documento": "cedula", "cedula_verificada": "cedula"}
VOTACION_ENTRADA = ("puesto_id", "puesto_texto", "puesto_votacion", "mesa", "donde", "municipio", "votacion_verificada")
# Lo que P no puede mandar (403 con el nombre del campo). El tipo y los líderes no están: P los suma con
# `personas.tipo` y `lideres.asignar` (`exigir_tipos_de_p`, `crear`, app/api/lideres.py)
VEDADOS_P = ("motivo_cambio_cedula", "puesto_votacion", "consentimiento_fecha")
FUERA_DE_ZONA = ("Esta persona no es de su zona: su tipo y su «Liderado por» los marcan el administrador, el "
                 "coordinador o quien la tiene asignada")


def _vacio(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or v in ([], {})


def validar_documento(numero: Any, tipo: str | None) -> str | None:
    """CC y TI: de 5 a 11 dígitos (`tx.cedula`); CE, PPT, PEP y PA: de 4 a 15 letras o números, solo en el panel."""
    if _vacio(numero):
        return None
    if tipo in (None, "CC", "TI"):
        c = tx.cedula(numero)
        if not c:
            raise HTTPException(422, "La cédula debe tener entre 5 y 11 dígitos")
        return c
    s = re.sub(r"[\s.-]", "", str(numero)).upper()
    if not re.fullmatch(r"[A-Z0-9]{4,15}", s):
        raise HTTPException(422, "El documento debe tener de 4 a 15 letras o números")
    return s


def _limpiar_simple(k: str, v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
    if k == "nombre":
        v = tx.nombre_visible(v)
        if not tx.nombre_norm(v):
            raise HTTPException(422, "El nombre no puede quedar vacío")
        return v
    if k == "correo":
        if _vacio(v):
            return None
        c = tx.correo(v)
        if not c:
            raise HTTPException(422, f"Correo no válido: {v}")
        return c
    if k in modelo.TIPOS_PERSONA:  # sí o no: sin dato es «no» (una ficha vieja no tiene el campo)
        return bool(v)
    if k in ("cedula_verificada", "jefe_hogar"):
        return None if v is None else bool(v)
    if k == "sexo":
        return v or None
    if k in CATALOGOS and not _vacio(v) and v not in CATALOGOS[k]:
        raise HTTPException(422, f"Valor no válido para {k}: {v}")
    return None if _vacio(v) else v


def numeros(texto: Any) -> list[str]:
    """Todos los números de un texto (varios separados por coma, espacio o «/»), normalizados; 422 si no hay ninguno."""
    tels = tx.telefonos(texto)
    if not _vacio(texto) and not tels:
        raise HTTPException(422, f"Teléfono no válido: {texto}")
    return list(dict.fromkeys(tels))


# ───────────────────────────── Cédula ─────────────────────────────

def _cedula_de_otra(db: Database, filtro: dict, pid: int | None, codigo: str, mensaje: str) -> None:
    """409 `codigo` con el id, el nombre y el lugar de otra ficha activa que cumpla `filtro`, si la hay."""
    otro = db.personas.find_one({**filtro, **bd.ACTIVA, "_id": {"$ne": pid}},
                                {"nombre": 1, "lugar_id": 1, "lugar_texto": 1})
    if otro:
        lg = db.lugares.find_one({"_id": otro.get("lugar_id")}, {"nombre": 1}) if otro.get("lugar_id") else None
        raise HTTPException(409, {"mensaje": f"{mensaje} {otro['nombre']}", "codigo": codigo,
                                  "id": otro["_id"], "nombre": otro["nombre"],
                                  "lugar": (lg or {}).get("nombre") or otro.get("lugar_texto")})


def cedula_ocupada(db: Database, c: str | None, pid: int | None = None, anteriores: bool = True) -> None:
    """409 `cedula_ocupada` si la cédula es de otra ficha activa (también como cédula anterior, salvo
    `anteriores=False`: A y K al editar, que reciben `cedula_anterior_de_otra`)."""
    if c:
        o = [{"cedula": c}, {"cedulas_anteriores": c}] if anteriores else [{"cedula": c}]
        _cedula_de_otra(db, {"$or": o}, pid, "cedula_ocupada", "La cédula ya pertenece a")


def cedula_anterior_de_otra(db: Database, c: str | None, pid: int) -> None:
    """409 `cedula_anterior_de_otra` si otra ficha activa tiene la cédula como anterior: A y K eligen unir las dos
    fichas o, si es otra persona, tomarla (`tomar_anterior`)."""
    if c:
        _cedula_de_otra(db, {"cedulas_anteriores": c}, pid, "cedula_anterior_de_otra", "Esa cédula es una anterior de")


def es_suprimida(db: Database, cedula: str | None = None, nombre: str | None = None, telefonos: list[str] = ()) -> bool:
    """¿Coincide con las huellas de alguien que pidió la supresión (cédula, o teléfono con nombre)?"""
    clave = bd.clave_supresion(db)
    hs = {bd.huella(clave, "cedula", cedula)} if cedula else set()
    if nombre:
        hs |= {bd.huella(clave, "nombre_tel", (t, nombre)) for t in telefonos or []}
    hs.discard(None)
    return bool(hs) and db.suprimidos.count_documents({"_id": {"$in": list(hs)}}, limit=1) > 0


SUPRIMIDA = {"mensaje": "Esta persona pidió que se suprimieran sus datos: no se puede registrar de nuevo",
             "codigo": "suprimida"}
# El motivo que queda en la auditoría cuando A o K cambian o borran una cédula sin escribir uno
MOTIVO_ADMIN = "Corrección del administrador"


def etapa_sin_anterior(cedula: str) -> dict:
    """Saca una cédula de `cedulas_anteriores` (conserva el orden de las demás) y la desliga de los registros de
    `origen` (su `cedula` y su `clave`, que en una fila con cédula es la cédula): la supresión de la ficha ya no la
    cuenta como suya (`bd.cedulas_de`) y una importación ya no lleva esa fila a esta ficha (`por_llave`)."""
    c = _lit(cedula)
    sin = {k: {"$cond": [{"$eq": [f"$$o.{k}", c]}, None, f"$$o.{k}"]} for k in ("cedula", "clave")}
    return {"$set": {
        "cedulas_anteriores": {"$filter": {"input": {"$ifNull": ["$cedulas_anteriores", []]}, "as": "x",
                                           "cond": {"$ne": ["$$x", c]}}},
        "origen": {"$cond": [{"$isArray": "$origen"}, {"$map": {"input": "$origen", "as": "o",
                                                                "in": {"$mergeObjects": ["$$o", sin]}}}, "$$REMOVE"]}}}


def liberar_cedula_anterior(db: Database, quien: Quien, cedula: str, pid: int) -> list[int]:
    """A y K le pusieron a la ficha `pid` una cédula que otras fichas activas tenían como anterior y eligieron tomarla
    (`tomar_anterior`: es otra persona): deja de ser anterior en esas fichas, cada una con su auditoría (enmascarada).
    Devuelve sus ids."""
    ids = [o["_id"] for o in db.personas.find({"cedulas_anteriores": cedula, **bd.ACTIVA, "_id": {"$ne": pid}},
                                              {"_id": 1})]
    for o in ids:
        db.personas.update_one({"_id": o, **bd.ACTIVA}, [etapa_sin_anterior(cedula), etapa_actualizado(quien)])
        bd.auditar(db, quien, "quitar_cedula_anterior", "persona", o,
                   {"cedula": acceso.enmascarar_cedula(cedula), "paso_a": pid}, campos=["cedula"])
    return ids


# ───────────────────────────── Expresiones de escritura ─────────────────────────────

def _vacio_expr(campo: str) -> dict:
    return {"$in": [{"$ifNull": [f"${campo}", None]}, [None, ""]]}


def _alterno_viejo(campo: str, nuevo: Any, ts: str, uid: Any) -> dict:
    """Si el valor actual no está vacío y cambia, va a `alternos` con su procedencia."""
    return {"$cond": [{"$and": [{"$not": [_vacio_expr(campo)]}, {"$ne": [f"${campo}", _lit(nuevo)]}]},
                      [{"campo": campo, "valor": f"${campo}",
                        "fuente": {"$ifNull": [f"$procedencia.{campo}.fuente", "panel"]}, "ts": ts, "uid": uid}], []]}


def _alterno_entrante(campo: str, nuevo: Any, ts: str, uid: Any) -> dict:
    """Modo «completar»: si ya tiene otro valor, el que llega va a `alternos`."""
    return {"$cond": [{"$and": [{"$not": [_vacio_expr(campo)]}, {"$ne": [f"${campo}", _lit(nuevo)]}]},
                      [{"campo": campo, "valor": _lit(nuevo), "fuente": "panel", "ts": ts, "uid": uid}], []]}


def expr_alternos(candidatos: list[dict]) -> dict:
    """`alternos` actuales más los candidatos que no repiten (campo, valor), con tope de 100 (se descarta el más viejo)."""
    actuales = {"$ifNull": ["$alternos", []]}
    pares = {"$map": {"input": actuales, "as": "y", "in": ["$$y.campo", "$$y.valor"]}}
    nuevos = {"$filter": {"input": {"$concatArrays": candidatos}, "as": "x",
                          "cond": {"$not": [{"$in": [["$$x.campo", "$$x.valor"], pares]}]}}}
    return {"$slice": [{"$concatArrays": [actuales, nuevos]}, -100]}


def _expr_reactivar(nums: list[str], cambios: dict, forzar: bool) -> dict:
    """En esos números, los cambios; sin `forzar`, solo en los que no son usables (vuelven a «sin verificar»)."""
    cond = {"$in": ["$$t.numero", _lit(nums)]}
    if not forzar:
        cond = {"$and": [cond, {"$not": [{"$in": [{"$ifNull": ["$$t.estado", "sin_verificar"]}, sorted(modelo.USABLES)]}]}]}
    return {"$set": {"telefonos": {"$map": {"input": modelo.TELS_ACTUALES, "as": "t", "in": {"$cond": [
        cond, {"$mergeObjects": ["$$t", _lit(cambios)]}, "$$t"]}}}}}


def _etapa_segundo(numero: str) -> dict:
    """Pone el número justo después del primer número usable (así queda como `telefono2`)."""
    otros = {"$filter": {"input": "$$a", "as": "t", "cond": {"$ne": ["$$t.numero", _lit(numero)]}}}
    este = {"$filter": {"input": "$$a", "as": "t", "cond": {"$eq": ["$$t.numero", _lit(numero)]}}}
    usable = {"$and": [{"$in": [{"$ifNull": ["$$t.estado", "sin_verificar"]}, sorted(modelo.USABLES)]},
                       {"$ne": ["$$t.no_contactar", True]}]}
    primero = {"$arrayElemAt": [{"$map": {"input": {"$filter": {"input": "$$o", "as": "t", "cond": usable}}, "as": "u",
                                          "in": "$$u.numero"}}, 0]}
    return {"$set": {"telefonos": {"$let": {"vars": {"a": modelo.TELS_ACTUALES}, "in": {"$let": {
        "vars": {"o": otros, "e": este}, "in": {"$let": {
            "vars": {"j": {"$indexOfArray": [{"$map": {"input": "$$o", "as": "t", "in": "$$t.numero"}},
                                             {"$ifNull": [primero, "-"]}]}},
            "in": {"$cond": [{"$lt": ["$$j", 0]}, {"$concatArrays": ["$$e", "$$o"]}, {"$concatArrays": [
                {"$slice": ["$$o", 0, {"$add": ["$$j", 1]}]}, "$$e",
                {"$slice": ["$$o", {"$add": ["$$j", 1]}, {"$max": [1, {"$size": "$$o"}]}]}]}]}}}}}}}}}


def etapas_telefonos(nums: list[str], quien: Quien, fuente: str, *, estado: str = "sin_verificar", forzar: bool = False,
                     whatsapp: bool | None = None, nota: str | None = None, posicion: int | None = None) -> list[dict]:
    """Pipeline que agrega `nums` (los que ya están solo suman la fuente), deja su estado (sin `forzar`, solo los que
    no eran usables vuelven a `estado`), y los pone en la posición 0 (principal) o 1. Termina derivando telefono y
    telefono2. Nunca se escribe una lista calculada en Python."""
    ts, hoy = bd.ahora(), modelo.hoy_local().isoformat()
    campos: dict = {"agregado_por": quien.uid}
    if whatsapp is not None:
        campos["whatsapp"] = whatsapp
    if nota:
        campos["nota"] = nota
    if estado != "sin_verificar":
        campos.update(estado=estado, estado_por=quien.uid, estado_en=ts)
    etapas = modelo.expr_unir_telefonos([modelo.telefono_nuevo(n, fuente, hoy, **campos) for n in nums])[:-1]
    etapas.append(_expr_reactivar(nums, {"estado": estado, "estado_por": quien.uid, "estado_en": ts}, forzar))
    extra = {k: v for k, v in (("whatsapp", whatsapp), ("nota", nota)) if v is not None}
    if extra:
        etapas.append(_expr_reactivar(nums, extra, True))
    if posicion == 0:
        etapas += modelo.expr_principal(nums[0])[:-1]
    elif posicion == 1:
        etapas.append(_etapa_segundo(nums[0]))
    etapas.append(modelo.ETAPA_DERIVAR_TELEFONOS)
    return etapas


def etapa_requiere(motivo: str, quien: Quien | None, nota: str | None = None, solo_si_falta: bool = True) -> dict:
    """Fija `requiere_actualizacion` (si no hay otro pendiente). Solo se borra con «Marcar como atendido»."""
    valor = {"motivo": motivo, "uid": getattr(quien, "uid", None), "usuario": getattr(quien, "usuario", None),
             "ts": bd.ahora(), "nota": nota}
    if not solo_si_falta:
        return {"$set": {"requiere_actualizacion": _lit(valor)}}
    return {"$set": {"requiere_actualizacion": {"$ifNull": ["$requiere_actualizacion", _lit(valor)]}}}


def etapa_sin_telefono() -> dict:
    """Si ya no queda ningún número usable, `requiere_actualizacion{motivo: "sin_telefono_valido"}` (deja a la persona
    en la lista de visitas de P)."""
    valor = {"motivo": "sin_telefono_valido", "uid": None, "usuario": None, "ts": bd.ahora(), "nota": None}
    return {"$set": {"requiere_actualizacion": {"$cond": [
        {"$and": [{"$eq": [{"$ifNull": ["$telefono", None]}, None]},
                  {"$eq": [{"$ifNull": ["$requiere_actualizacion", None]}, None]},
                  {"$gt": [{"$size": {"$ifNull": ["$telefonos", []]}}, 0]}]},
        _lit(valor), "$requiere_actualizacion"]}}}


def etapa_actualizado(quien: Quien) -> dict:
    ts = bd.ahora()
    return {"$set": {"actualizado_en": ts, "actualizado_por": _lit({**autor(quien), "ts": ts})}}


def etapa_avance(claves: list[str], quien: Quien) -> dict | None:
    """`avance.<clave>` solo la primera vez en la vida de la ficha: vaciar y volver a llenar no suma."""
    if not claves:
        return None
    marca = {"uid": quien.uid, "ts": bd.ahora()}
    return {"$set": {"avance": {"$mergeObjects": [{"$ifNull": ["$avance", {}]}, {
        k: {"$ifNull": [f"$avance.{k}", _lit(marca)]} for k in claves}]}}}


def escribir(db: Database, pid: int, etapas: list[dict], condiciones: list[dict] | None = None) -> bool:
    """Una escritura condicional sobre la ficha activa. 409 si se unió o se suprimió; False si no se cumplieron las
    `condiciones` (quien llama decide el 409)."""
    etapas = [e for e in etapas if e]
    if not etapas:
        return True
    q = {"$and": [{"_id": pid}, dict(bd.ACTIVA), *(condiciones or [])]}
    try:
        res = db.personas.update_one(q, etapas)
    except DuplicateKeyError:
        raise HTTPException(409, {"mensaje": "La cédula ya pertenece a otra ficha", "codigo": "cedula_ocupada"}) from None
    if res.matched_count:
        return True
    if db.personas.count_documents({"_id": pid, **bd.ACTIVA}, limit=1) == 0:
        raise HTTPException(409, NO_ACTIVA)
    return False


# ───────────────────────────── Votación ─────────────────────────────

def _puestos(db: Database) -> list[dict]:
    aj = modelo.leer_ajustes(db)
    return list(db.puestos.find({"eleccion": aj.get("eleccion_vigente"), "activo": {"$ne": False}})) or \
        list(db.puestos.find({"activo": {"$ne": False}}))


MESA_MAX_ADMIN = 999  # la mesa más alta que guardan A y K a mano (`mesa_libre`); si no, hasta las mesas del puesto


def cambios_votacion(db: Database, datos: dict, quien: Quien, fuente: str = "panel", completar: bool = False) -> dict:
    """Las claves de `votacion` que cambian (1.4), validadas contra el catálogo. {} si no hay nada de votación. Una
    mesa fuera de las del puesto queda «por confirmar» (sin número), salvo la que A y K escriben a mano
    (`mesa_libre`): de 1 a 999 se guarda. Con un puesto de otra elección (el elegido o, si no se cambia el puesto, el
    que ya tiene la ficha) la votación conserva esa elección y queda «por confirmar»."""
    if not any(k in datos for k in VOTACION_ENTRADA):
        return {}
    v: dict = {}
    puesto = None
    cambia_puesto = any(k in datos for k in ("puesto_id", "puesto_texto", "puesto_votacion"))
    texto = datos.get("puesto_texto") if "puesto_texto" in datos else datos.get("puesto_votacion")
    if datos.get("puesto_id") is not None:
        # Un puesto que se está borrando (`borrando`, app/api/ajustes.py) ya no se elige
        puesto = db.puestos.find_one({"_id": datos["puesto_id"], "borrando": {"$ne": True}})
        if puesto is None:
            raise HTTPException(422, "El puesto no existe")
        v.update(puesto_id=puesto["_id"], puesto_nombre=puesto.get("nombre"), puesto_texto=None)
    elif cambia_puesto:
        if _vacio(texto):
            v.update(puesto_id=None, puesto_nombre=None, puesto_texto=None)
        else:
            texto = str(texto).strip()
            pid_, ambiguo = modelo.reconocer_puesto(texto, _puestos(db))
            if pid_ is not None:
                puesto = db.puestos.find_one({"_id": pid_})
                v.update(puesto_id=pid_, puesto_nombre=(puesto or {}).get("nombre"), puesto_texto=None)
            else:
                v.update(puesto_id=None, puesto_nombre=None, puesto_texto=texto)
                if ambiguo:
                    v["estado"] = "por_confirmar"
    # El puesto que ya tiene la ficha: da el tope de la mesa (si no se eligió otro) y la elección (si no se cambia)
    guardado = None
    if puesto is None and datos.get("_pid") and ("mesa" in datos or not cambia_puesto):
        actual = (db.personas.find_one({"_id": datos["_pid"]}, {"votacion.puesto_id": 1}) or {}).get("votacion")
        if isinstance(actual, dict) and actual.get("puesto_id") is not None:
            guardado = db.puestos.find_one({"_id": actual["puesto_id"]})
    if "mesa" in datos:
        bruto = datos["mesa"]
        if _vacio(bruto):
            v.update(mesa=None, mesa_texto=None)
        else:
            n = modelo.normalizar_mesa(bruto)
            tope = (puesto or guardado or {}).get("mesas") or modelo.MESAS_SIN_CATALOGO
            if datos.get("mesa_libre") and getattr(quien, "administra", False):
                tope = MESA_MAX_ADMIN  # A y K, a mano: la mesa que digan, aunque el catálogo tenga menos
            texto_mesa = str(bruto).strip() if isinstance(bruto, str) and not bruto.strip().isdigit() else None
            if n is None or not 1 <= n <= tope:
                v.update(mesa=None, mesa_texto=str(bruto).strip(), estado="por_confirmar")
            else:
                v.update(mesa=n, mesa_texto=texto_mesa)
    if "donde" in datos and datos["donde"]:
        v["donde"] = datos["donde"]
        if datos["donde"] != "otro_municipio":
            v["municipio"] = None
    if datos.get("municipio") is not None:
        v["municipio"] = str(datos["municipio"]).strip() or None
    if not v and "votacion_verificada" not in datos:
        return {}
    eleccion = modelo.leer_ajustes(db).get("eleccion_vigente")
    efectivo = puesto if cambia_puesto else guardado
    if efectivo is not None and efectivo.get("eleccion") != eleccion and datos.get("donde") in (None, "yondo"):
        # Un puesto de otra elección (fuera del catálogo vigente) no pasa a la vigente: conserva la suya, por confirmar
        eleccion = efectivo.get("eleccion")
        v["estado"] = "por_confirmar"
    if "estado" not in v:
        if datos.get("votacion_verificada") is True:
            v["estado"] = "verificado"
        elif not completar:
            v["estado"] = "sin_verificar"
    if datos.get("votacion_verificada") is True and v.get("estado") == "verificado":
        v["fuente"] = "titular"
    else:
        v["fuente"] = fuente
    v.update(eleccion=eleccion, registrado_por=quien.uid, registrado_en=bd.ahora())
    if "donde" not in v and (v.get("puesto_id") is not None or v.get("puesto_texto")):
        v["donde"] = "yondo"
    return v


CLAVES_VOTACION = ("puesto_id", "puesto_texto", "mesa", "mesa_texto", "donde", "municipio")


def etapas_votacion(v: dict, quien: Quien, completar: bool = False) -> tuple[list[dict], list[dict]]:
    """(etapas, candidatos a alternos). La votación se escribe siempre con $mergeObjects sobre su valor actual (un
    `$set "votacion.mesa"` sobre un null falla). En modo completar solo se llenan las claves vacías."""
    if not v:
        return [], []
    ts = bd.ahora()
    actual = {"$ifNull": ["$votacion", {}]}
    if completar:
        nuevo = {k: {"$cond": [{"$eq": [{"$ifNull": [f"$votacion.{k}", None]}, None]}, _lit(x), f"$votacion.{k}"]}
                 for k, x in v.items()}
        cambia = {"$or": [{"$ne": [{"$ifNull": [f"$votacion.{k}", None]}, None]} for k in CLAVES_VOTACION if k in v]
                  or [False]}
        candidatos = [{"$cond": [{"$and": [{"$eq": [{"$type": "$votacion"}, "object"]}, cambia,
                                           {"$or": [{"$ne": [f"$votacion.{k}", _lit(v[k])]} for k in CLAVES_VOTACION
                                                    if k in v and v[k] is not None] or [False]}]},
                                 [{"campo": "votacion", "valor": _lit({k: v.get(k) for k in CLAVES_VOTACION}),
                                   "fuente": v.get("fuente") or "panel", "ts": ts, "uid": quien.uid}], []]}]
        etapas = [{"$set": {"votacion": {"$mergeObjects": [actual, nuevo]}}}]
    else:
        cambia = {"$or": [{"$and": [{"$ne": [{"$ifNull": [f"$votacion.{k}", None]}, None]},
                                    {"$ne": [f"$votacion.{k}", _lit(v[k])]}]} for k in CLAVES_VOTACION if k in v]
                  or [False]}
        candidatos = [{"$cond": [{"$and": [{"$eq": [{"$type": "$votacion"}, "object"]}, cambia]},
                                 [{"campo": "votacion", "valor": {k: f"$votacion.{k}" for k in CLAVES_VOTACION},
                                   "fuente": {"$ifNull": ["$votacion.fuente", "panel"]}, "ts": ts, "uid": quien.uid}],
                                 []]}]
        etapas = [{"$set": {"votacion": {"$mergeObjects": [actual, _lit(v)]}}}]
    etapas.append(modelo.ETAPA_DERIVAR_VOTACION)
    return etapas, candidatos


# ───────────────────────────── Autorización (1.6) ─────────────────────────────

class AutorizacionIn(BaseModel):
    estado: Literal["si", "no", "revocada", "pendiente"]
    medio: str | None = Field(None, max_length=40)
    canales: list[str] = Field(default_factory=list, max_length=10)
    sensibles: list[str] = Field(default_factory=list, max_length=5)
    evidencia: str | None = Field(None, max_length=500)
    mayor_declarado: bool = False
    fecha_declarada: str | None = Field(None, max_length=10)
    nota: str | None = Field(None, max_length=1000)
    reunion_id: int | None = None

    @field_validator("fecha_declarada")
    @classmethod
    def _f(cls, v):
        return fecha_iso(v) or None


def validar_autorizacion(db: Database, a: AutorizacionIn, quien: Quien, previo: str | None = None) -> dict:
    """Reglas por rol (1.6). Devuelve los campos del evento. `previo`: el `consentimiento` que tiene la persona (None
    en un alta). El «sí» del planillero va sin más pasos, salvo para quien dijo «no»: devolverle el «sí» sigue pidiendo
    medio, evidencia, canales y «mayor de 18»."""
    canales = list(dict.fromkeys(a.canales or []))
    if set(canales) - set(modelo.CANALES_AUTORIZACION):
        raise HTTPException(422, "Canal de autorización desconocido")
    if a.medio is not None and a.medio not in modelo.MEDIOS_AUTORIZACION:
        raise HTTPException(422, "Medio de autorización desconocido")
    sens = list(dict.fromkeys(a.sensibles or []))
    if set(sens) - set(modelo.SENSIBLES):
        raise HTTPException(422, "Categoría sensible desconocida")
    evidencia = (a.evidencia or "").strip() or None
    medio, implicitos = a.medio, False
    if quien.administra:
        if a.estado == "si" and not canales and medio in (None, "panel"):
            implicitos = True  # el «sí» heredado del panel (tests/test_datos.py:171): llamada, WhatsApp y SMS
        medio = medio or "panel"
    else:
        if a.estado == "pendiente":
            raise _prohibido("Solo el administrador corrige una autorización a «pendiente»")
        if medio in ("panel", "migrado", "declarado_planilla", "fusion"):
            raise HTTPException(422, "Ese medio no se puede usar desde aquí")
        # El planillero registra el «sí» sin más pasos (medio, evidencia, canales y «mayor de 18» quedan opcionales)
        # para actualizar y guardar rápido en campo, salvo si la persona dijo «no». El consultor sigue con 1.6
        relajado = quien.rol == "planillero" and previo != "no"
        if a.estado == "si":
            permitidos = modelo.MEDIOS_POR_ROL.get(quien.rol, [])
            if (medio is None and not relajado) or (medio is not None and medio not in permitidos):
                raise HTTPException(422, f"Use uno de estos medios: {', '.join(modelo.MEDIOS_AUTORIZACION[m] for m in permitidos)}")
        if a.estado == "si" and not relajado:
            if not evidencia:
                raise HTTPException(422, "Escriba la evidencia de la autorización (por ejemplo, planilla y folio)")
            if not canales:
                raise HTTPException(422, "Marque al menos un canal autorizado")
            if not a.mayor_declarado:
                raise HTTPException(422, "Marque «Declara ser mayor de 18 años»")
        medio = medio or ("verbal_telefono" if quien.rol == "consultor" else "verbal_presencial")
    if sens:
        if a.estado != "si":
            raise HTTPException(422, "Los datos sensibles solo se autorizan con un «sí»")
        if not modelo.leer_ajustes(db).get("sensibles_activos"):
            raise HTTPException(422, "Los datos sensibles están desactivados")
        if medio not in ("escrito", "formulario") and not evidencia:
            raise HTTPException(422, "Los datos sensibles exigen autorización escrita, por formulario o con evidencia")
    return {"estado": a.estado, "medio": medio, "canales": canales if a.estado == "si" else [],
            "canales_implicitos": implicitos, "sensibles": sens, "mayor_declarado": bool(a.mayor_declarado),
            "evidencia": evidencia, "fecha_declarada": a.fecha_declarada, "nota": (a.nota or "").strip() or None,
            "reunion_id": a.reunion_id}


def sumar_dias_habiles(desde: date, dias: int) -> date:
    d, n = desde, 0
    while n < dias:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return d


def crear_solicitud(db: Database, pid: int | None, tipo: str, quien: Quien | None, descripcion: str | None,
                    canal: str | None = None) -> int:
    """`solicitudes` (1.8) con su plazo legal en días hábiles. Marca `reclamo_en_tramite` en la ficha."""
    plazos = {"consulta": 10, "registro": None}
    dias = plazos.get(tipo, 15)
    sid = bd.siguiente_id(db, "solicitudes")
    ts = bd.ahora()
    db.solicitudes.insert_one({
        "_id": sid, "persona_id": pid, "tipo": tipo, "canal": canal, "descripcion": descripcion,
        "creado_por": autor(quien) if quien else None, "ts": ts,
        "vence": sumar_dias_habiles(modelo.hoy_local(), dias).isoformat() if dias else None,
        "estado": "pendiente", "respuesta": None, "resuelto_por": None, "resuelto_en": None})
    if pid is not None and tipo != "registro":
        db.personas.update_one({"_id": pid}, {"$set": {"reclamo_en_tramite": True}})
    return sid


def derivar_autorizacion(db: Database, pid: int) -> dict:
    """Escribe en la ficha los campos derivados de sus eventos (`consentimiento_vigente`) y recalcula el abordaje (que
    pasa a «no contactar» con un «no»). Con «no», borra los sensibles y, si antes no lo tenía, las conversaciones del
    asistente que vieron a la persona (`bd.olvidar_en_conversaciones`)."""
    eventos = list(db.autorizaciones.find({"persona_id": pid}))
    d = modelo.consentimiento_vigente(eventos)
    cambios = dict(d)
    if d["consentimiento"] == "no":
        cambios.update(sensibles={}, sensibles_autorizados=[])
    antes = db.personas.find_one_and_update({"_id": pid}, {"$set": cambios}, projection={"consentimiento": 1})
    if d["consentimiento"] == "no" and (antes or {}).get("consentimiento") != "no":
        bd.olvidar_en_conversaciones(db, [pid])
    from . import acercamientos as ac  # aquí: acercamientos importa este módulo
    ac.recalcular_abordaje(db, pid)
    return d


def registrar_autorizacion(db: Database, pid: int, quien: Quien, evento: dict, acercamiento_id: int | None = None) -> int:
    """Inserta el evento (solo inserción) y deriva la ficha. «revocada» abre una solicitud de revocatoria."""
    aid = bd.siguiente_id(db, "autorizaciones")
    aviso = modelo.leer_ajustes(db).get("aviso_privacidad") or {}
    db.autorizaciones.insert_one({
        "_id": aid, "persona_id": pid, **evento, "evidencia_sha256": None, "evidencia_fila": None,
        "texto_version": aviso.get("version"), "acercamiento_id": acercamiento_id, "uid": quien.uid,
        "usuario": quien.usuario, "rol": quien.rol, "capturado_por": None, "confirmada_por": None,
        "clave_migracion": None, "ts": bd.ahora()})
    derivar_autorizacion(db, pid)
    if evento["estado"] == "revocada":
        crear_solicitud(db, pid, "revocatoria", quien, "Revocó la autorización")
    bd.auditar(db, quien, "autorizacion", "persona", pid,
               {"autorizacion_id": aid, "medio": evento.get("medio"), "canales": evento.get("canales")},
               campos=["autorizacion"], estado=evento["estado"])
    return aid


@r.post("/personas/{pid}/autorizacion")
def autorizar(pid: int, body: AutorizacionIn, request: Request, db: Database = Depends(obtener_db),
              quien: Quien = Depends(requiere("personas.autorizacion"))):
    previa = _idempotente(db, quien, request)
    if previa is not None:
        return previa
    p = proyeccion.persona_activa(db, pid)
    exigir_ficha_consultor(db, p, quien)
    proyeccion.exigir_tratable(p, quien, "autorizacion")
    if not quien.administra and p.get("consentimiento") == "no" and body.estado != "si":
        raise HTTPException(409, dict(proyeccion.NO_AUTORIZO))
    evento = validar_autorizacion(db, body, quien, p.get("consentimiento"))
    registrar_autorizacion(db, pid, quien, evento)
    escribir(db, pid, [etapa_actualizado(quien)])
    bd.recalcular_completitud(db, [pid])
    return _guardar_idem(db, quien, request, 200, ficha_respuesta(db, quien, pid), pid)


# ───────────────────────────── Edición ─────────────────────────────

BASE_A_CAMPO = {"puesto_id": "votacion.puesto_id", "puesto_texto": "votacion.puesto_texto", "donde": "votacion.donde",
                "municipio": "votacion.municipio"}
BASE_PERMITIDOS = frozenset(SIMPLES) | {"cedula", "tipo_documento", "telefono", "telefono2", "lugar_id", "mesa",
                                       "puesto_votacion", "consentimiento", "consentimiento_fecha",
                                       *BASE_A_CAMPO.values()}
# Sí o no: la ficha los entrega como bool y una ficha vieja puede no tener el campo (o tenerlo en null), que cuenta como
# «no». Sin esto, marcar «Vi el documento» en una ficha vieja daba un 409 «cambiada» falso y no se guardaba nada
BASE_SI_NO = frozenset({*modelo.TIPOS_PERSONA, "cedula_verificada"})


def _condiciones_base(base: dict | None) -> list[dict]:
    """La comparación por campo: la escritura solo se aplica si cada campo sigue con el valor que el cliente mostró."""
    out = []
    for k, v in (base or {}).items():
        campo = BASE_A_CAMPO.get(k, k)
        if campo not in BASE_PERMITIDOS:
            continue
        if not (v is None or isinstance(v, (str, int, float, bool))):
            raise HTTPException(422, f"Valor de base no válido para {k}")
        if campo in BASE_SI_NO:  # una ficha vieja no tiene el campo: cuenta como «no»
            out.append({campo: True} if v else {campo: {"$ne": True}})
            continue
        out.append({campo: {"$in": [None, ""]}} if _vacio(v) else {campo: v})
    return out


def _cambiada(db: Database, pid: int, base: dict, quien: Quien) -> HTTPException:
    p = db.personas.find_one({"_id": pid}) or {}
    campos, valores = [], {}
    menor = modelo.es_menor(p)
    for k, v in (base or {}).items():
        campo = BASE_A_CAMPO.get(k, k)
        if campo not in BASE_PERMITIDOS:
            continue
        actual = p
        for parte in campo.split("."):
            actual = actual.get(parte) if isinstance(actual, dict) else None
        if campo in BASE_SI_NO:
            actual, v = bool(actual), bool(v)
        if (None if _vacio(actual) else actual) != (None if _vacio(v) else v):
            campos.append(k)
            valores[k] = None if (k in ("telefono", "telefono2") and menor and not quien.administra) else actual
    return HTTPException(409, {"mensaje": "Otra persona cambió estos datos mientras usted editaba", "codigo": "cambiada",
                               "campos": campos, "valores_actuales": valores})


def _detalle(k: str, antes: Any, despues: Any, ctx_sens: set) -> dict:
    """Entrada de la auditoría con las máscaras de 1.9 (cédulas: 3 últimos dígitos; lo sensible, oculto)."""
    if k in ("cedula", "cedulas_anteriores"):
        return {"antes": acceso.enmascarar_cedula(antes), "despues": acceso.enmascarar_cedula(despues)}
    if k in (*modelo.TIPOS_PERSONA, "lideres", "sensibles"):
        return {"antes": "(oculto)", "despues": "(oculto)"}
    if k == "etiquetas":
        f = lambda xs: ["(oculto)" if e in ctx_sens else e for e in xs or []]  # noqa: E731
        return {"antes": f(antes), "despues": f(despues)}
    return {"antes": antes, "despues": despues}


def exigir_tipos_de_p(db: Database, quien: Quien, p: dict, datos: dict, completar: bool) -> None:
    """Los tipos de persona que manda quien no administra, antes de escribir nada: necesita `personas.tipo` (403), solo
    suma (fuera de Completar, un tipo en «no» es 403 siempre, lo tenga o no la persona) y solo marca en las personas de
    su zona o que registró (403 `fuera_de_zona`). Ninguna respuesta depende del tipo que la persona ya tiene: diría si
    es líder. En Completar un «no» se ignora, como siempre (Completar solo suma)."""
    tipos = [t for t in modelo.TIPOS_PERSONA if t in datos]
    if not tipos:
        return
    if not quien.puede("personas.tipo"):
        raise _prohibido(f"Su rol no puede cambiar «{tipos[0]}»", campo=tipos[0])
    if not completar:
        for t in tipos:
            if not datos[t]:
                raise _prohibido("Su rol solo marca un tipo: quitarlo lo hace el administrador o el coordinador",
                                 campo=t)
    marcados = [t for t in tipos if datos[t]]
    if marcados and not proyeccion.tipo_visible(db, quien, p):
        raise _prohibido(FUERA_DE_ZONA, codigo="fuera_de_zona", campo=marcados[0])


def reubicada(db: Database, quien: Quien, p: dict) -> dict:
    """Lo que se suma al `$set` de una escritura en la que un planillero le cambia el barrio, la dirección o la
    ubicación a una persona cuyo tipo no ve (no es de su zona ni la registró él): su uid queda en `reubicada_por` y,
    para él, su zona ya no cuenta en esa persona (`proyeccion.tipo_visible`). Si no, la movería a su zona, leería su
    tipo y su «Liderado por» (y los marcaría) y la devolvería. Va en la misma escritura que el cambio: la respuesta (y
    cualquier lectura que llegue en medio) ya no trae el tipo. El cambio de barrio sigue permitido. A, K, C y quien ya
    la veía: nada. `p`, la ficha de antes de escribir, con `proyeccion.CAMPOS_TIPO_VISIBLE`."""
    if quien.administra or not _es_planillero(quien) or proyeccion.tipo_visible(db, quien, p):
        return {}
    return {"reubicada_por": {"$setUnion": [{"$ifNull": ["$reubicada_por", []]}, [quien.uid]]}}


@r.patch("/personas/{pid}")
def editar(pid: int, body: PersonaIn, modo: Literal["completar"] | None = None, db: Database = Depends(obtener_db),
           quien: Quien = Depends(requiere("personas.editar"))):
    antes = proyeccion.persona_activa(db, pid)
    proyeccion.exigir_tratable(antes, quien, "editar")
    datos = body.model_dump(exclude_unset=True)
    base = datos.pop("base", None)
    completar = modo == "completar"
    p_rol = _es_planillero(quien)
    adm = quien.administra
    if base and not adm:
        # Lo que el rol no ve no se compara, y el tipo tampoco: P solo lo suma y sumar es idempotente, así que no hace
        # falta comparar, y un 409 «cambiada» (o su ausencia) nunca dice si alguien es líder, votante o concejal
        base = {k: v for k, v in base.items() if k not in VEDADOS_P and k not in modelo.TIPOS_PERSONA}
    ts = bd.ahora()
    avisos_op: list[str] = []
    if p_rol:
        for k in VEDADOS_P:
            if k in datos and not (k == "consentimiento_fecha" and datos.get("consentimiento")):
                raise _prohibido(f"Su rol no puede cambiar «{k}»", campo=k)
    if not adm:
        exigir_tipos_de_p(db, quien, antes, datos, completar)
    condiciones = _condiciones_base(base)
    sets: dict = {}
    candidatos: list[dict] = []
    procedencia: dict = {}
    etapas_extra: list[dict] = []
    diff: dict = {}
    despues = dict(antes)
    sens_et = proyeccion.etiquetas_sensibles(db)

    def poner(k: str, v: Any) -> None:
        actual = antes.get(k)
        if k in modelo.TIPOS_PERSONA:
            # Sí o no (sin el campo es «no»). Completar solo suma un tipo, nunca lo quita; P tampoco (un «no» suyo ya
            # tuvo su 403 en `exigir_tipos_de_p`). Lo que marca una persona queda con su procedencia: la importación no
            # lo vuelve a cambiar (importar.marcar_tipo)
            actual = bool(actual)
            if actual == v or (completar and not v):
                return
            sets[k] = _lit(v)
            procedencia[k] = {"fuente": "panel", "ts": ts, "uid": quien.uid}
            diff[k] = _detalle(k, actual, v, sens_et)
            despues[k] = v
            return
        if (None if _vacio(actual) else actual) == v:
            return
        if v is None and not _vacio(actual) and p_rol:
            raise HTTPException(422, "Pida la corrección al administrador: su rol no puede vaciar un dato")
        if completar and not _vacio(actual):
            if k in modelo.CAMPOS_PROCEDENCIA and v is not None:
                candidatos.append(_alterno_entrante(k, v, ts, quien.uid))
            avisos_op.append(f"«{modelo.ETIQUETAS_CAMPOS.get(k, k)}» ya tenía otro valor: el nuevo quedó como alterno")
            return
        if completar:
            sets[k] = {"$cond": [_vacio_expr(k), _lit(v), f"${k}"]}
        else:
            sets[k] = _lit(v)
            if k in modelo.CAMPOS_PROCEDENCIA:
                candidatos.append(_alterno_viejo(k, v, ts, quien.uid))
        if k in modelo.CAMPOS_PROCEDENCIA:
            procedencia[k] = {"fuente": "panel", "ts": ts, "uid": quien.uid}
        diff[k] = _detalle(k, actual, v, sens_et)
        despues[k] = v

    # Campos simples
    for k in SIMPLES:
        if k in datos:
            poner(k, _limpiar_simple(k, datos[k]))
    if "nombre" in sets:
        despues["nombre_norm"] = tx.nombre_norm(despues["nombre"])
        sets["nombre_norm"] = _lit(despues["nombre_norm"]) if not completar else sets["nombre"]
        sets["nombre_fon"] = _lit(modelo.claves_foneticas(despues["nombre"]))
    # Edad y fecha: edad_ref y los derivados se escriben juntos
    if "edad" in sets or "fecha_nacimiento" in sets:
        if "edad" in sets and despues.get("edad") is not None:
            despues["edad_ref"] = modelo.hoy_local().isoformat()
            sets["edad_ref"] = _lit(despues["edad_ref"])
        nac = modelo.calcular_nac(despues)
        for k2, v2 in nac.items():
            sets[k2] = _lit(v2)
    # Cédula y tipo de documento
    if "cedula" in datos or "tipo_documento" in datos:
        tipo = datos.get("tipo_documento", antes.get("tipo_documento"))
        nueva = validar_documento(datos["cedula"], tipo) if "cedula" in datos else antes.get("cedula")
        actual = antes.get("cedula") or None
        if nueva != actual:
            if actual and completar:
                raise HTTPException(422, "La cédula escrita es distinta de la de esta ficha: son personas diferentes")
            if actual and p_rol:
                raise _prohibido("Su rol no puede cambiar una cédula existente; pida la corrección al administrador",
                                 campo="cedula")
            motivo = (body.motivo_cambio_cedula or "").strip()
            if actual and not motivo and not adm:
                raise HTTPException(422, "Escriba el motivo del cambio de cédula")
            # La cédula actual de otra ficha activa: 409 para todos (son personas distintas o hay que unirlas). Una que
            # otra ficha solo tiene como anterior: A y K eligen unirlas (409 `cedula_anterior_de_otra`) o, si es otra
            # persona, tomarla (`tomar_anterior`: deja de ser anterior allá, `liberar_cedula_anterior`)
            cedula_ocupada(db, nueva, pid, anteriores=not adm)
            if adm and not body.tomar_anterior:
                cedula_anterior_de_otra(db, nueva, pid)
            if nueva and es_suprimida(db, nueva):
                # Quien pidió la supresión no vuelve a entrar, salvo que A o K lo fuercen y esta misma petición registre
                # que el titular volvió a autorizar (un «sí» de antes de la supresión no vale), como en el alta
                if not (adm and body.forzar_suprimida):
                    raise HTTPException(409, dict(SUPRIMIDA))
                if datos.get("consentimiento") != "si":
                    raise HTTPException(422, "Registre la nueva autorización del titular («Sí autoriza»)")
                diff["suprimida_forzada"] = True
            sets["cedula"] = _lit(nueva)
            sets["cedula_origen"] = _lit("panel" if nueva else None)
            # La de antes pasa a anteriores; la nueva, si era una anterior de esta misma ficha, deja de serlo (también
            # cuando la ficha no tenía cédula)
            sets["cedulas_anteriores"] = {"$setDifference": [
                {"$setUnion": [{"$ifNull": ["$cedulas_anteriores", []]}, [actual] if actual else []]},
                _lit([nueva] if nueva else [])]}
            if actual:
                candidatos.append(_alterno_viejo("cedula", nueva, ts, quien.uid))
                condiciones.append({"cedula": actual})
            else:
                condiciones.append({"cedula": {"$in": [None, ""]}})
            procedencia["cedula"] = {"fuente": "panel", "ts": ts, "uid": quien.uid}
            diff["cedula"] = _detalle("cedula", actual, nueva, sens_et)
            if motivo or actual:
                diff["motivo_cambio_cedula"] = motivo or MOTIVO_ADMIN
            despues["cedula"] = nueva
            if nueva and "tipo_documento" not in datos and not antes.get("tipo_documento"):
                datos["tipo_documento"] = "CC"
        if "tipo_documento" in datos and datos["tipo_documento"] != antes.get("tipo_documento"):
            if p_rol and antes.get("cedula") and "cedula" not in sets:
                raise _prohibido("Su rol no puede cambiar el tipo de documento de una cédula existente",
                                 campo="tipo_documento")
            poner("tipo_documento", datos["tipo_documento"])
    if p_rol and datos.get("cedula") and despues.get("tipo_documento") == "TI":
        raise HTTPException(422, "No se registran menores de edad")
    # Lugar
    if "lugar_id" in datos and datos["lugar_id"] != antes.get("lugar_id"):
        if datos["lugar_id"] is None and p_rol and antes.get("lugar_id") is not None:
            raise HTTPException(422, "Pida la corrección al administrador: su rol no puede vaciar un dato")
        lg = db.lugares.find_one({"_id": datos["lugar_id"]}) if datos["lugar_id"] else None
        if datos["lugar_id"] and lg is None:
            raise HTTPException(422, "Lugar no existe")
        if not (completar and antes.get("lugar_id") is not None):
            sets.update(lugar_id=_lit(lg["_id"] if lg else None), zona=_lit(lg["zona"] if lg else None))
            # Barrio o vereda elegido a mano: se conserva al recalcular y la persona sigue el punto del lugar (o el de
            # su placa). Un punto puesto en el mapa no se mueve. Quitar el lugar vuelve a la ubicación automática.
            if antes.get("geo_manual") not in bd.PUNTO_MANUAL:
                sets["geo_manual"] = _lit("lugar" if lg else False)
            diff["lugar_id"] = {"antes": antes.get("lugar_id"), "despues": datos["lugar_id"]}
            despues["lugar_id"] = datos["lugar_id"]
    # Teléfonos (1.2): todos los números del texto; el primero a la posición 0 (o 1 para telefono2)
    etapas_tel: list[dict] = []
    for campo, posicion in (("telefono", 0), ("telefono2", 1)):
        if campo not in datos:
            continue
        if _vacio(datos[campo]):
            actual = antes.get(campo)
            if not actual:
                continue
            if not adm:
                raise HTTPException(422, "Use «Marcar como equivocado» o «Ya no lo usa»")
            etapas_tel += modelo.expr_estado_telefono(actual, {"estado": "retirado", "estado_por": quien.uid,
                                                              "estado_en": ts})
            diff[campo] = {"antes": actual, "despues": None, "retirado": True}
            continue
        nums = numeros(datos[campo])
        if nums == [antes.get(campo)] and campo == "telefono":
            continue
        etapas_tel += etapas_telefonos(nums, quien, "panel", posicion=None if completar else posicion)
        diff[campo] = {"antes": antes.get(campo), "despues": nums[0] if len(nums) == 1 else nums}
        despues["telefonos"] = modelo.unir_telefonos(modelo.telefonos_de(despues), nums)
        despues.update(modelo.derivar_telefonos(despues["telefonos"]))
    # Votación
    dv = {k: datos[k] for k in VOTACION_ENTRADA if k in datos}
    etapas_v: list[dict] = []
    if dv:
        if p_rol:
            vacios = [k for k in ("puesto_id", "puesto_texto", "mesa") if k in dv and _vacio(dv[k])]
            v_act = antes.get("votacion") if isinstance(antes.get("votacion"), dict) else {}
            if any((k == "mesa" and (v_act.get("mesa") is not None or antes.get("mesa")))
                   or (k != "mesa" and (v_act.get("puesto_id") is not None or v_act.get("puesto_texto")
                                        or antes.get("puesto_votacion"))) for k in vacios):
                raise HTTPException(422, "Pida la corrección al administrador: su rol no puede vaciar un dato")
        v = cambios_votacion(db, {**dv, "_pid": pid, "mesa_libre": datos.get("mesa_libre")}, quien, completar=completar)
        etapas_v, cand_v = etapas_votacion(v, quien, completar)
        candidatos += cand_v
        if v:
            procedencia["votacion"] = {"fuente": "panel", "ts": ts, "uid": quien.uid}
            diff["votacion"] = {"antes": {k: (antes.get("votacion") or {}).get(k) for k in CLAVES_VOTACION}
                                if isinstance(antes.get("votacion"), dict) else None,
                                "despues": {k: v.get(k) for k in CLAVES_VOTACION if k in v}}
            despues["votacion"] = {**(antes.get("votacion") if isinstance(antes.get("votacion"), dict) else {}), **v}
    # Etiquetas (con etiquetas_base: la diferencia; P nunca toca las sensibles)
    if body.etiquetas is not None:
        validas = {e["_id"] for e in db.etiquetas.find({}, {"_id": 1})}
        nuevas = [e for e in dict.fromkeys(body.etiquetas) if e in validas]
        if p_rol and set(nuevas) & sens_et:
            raise _prohibido("Su rol no puede usar esa etiqueta", campo="etiquetas")
        if body.etiquetas_base is not None:
            base_et = set(body.etiquetas_base)
            agregar = [e for e in nuevas if e not in base_et]
            quitar = [e for e in base_et - set(nuevas) if not (p_rol and e in sens_et)]
            if agregar or quitar:
                sets["etiquetas"] = {"$setDifference": [{"$setUnion": [{"$ifNull": ["$etiquetas", []]}, _lit(agregar)]},
                                                        _lit(quitar)]}
                diff["etiquetas"] = _detalle("etiquetas", sorted(base_et), nuevas, sens_et)
        else:
            actuales = list(antes.get("etiquetas") or [])
            if p_rol:
                guardadas = [e for e in actuales if e in sens_et]
                final = list(dict.fromkeys(guardadas + nuevas))
                if set(final) != set(actuales):
                    sets["etiquetas"] = {"$concatArrays": [
                        {"$filter": {"input": {"$ifNull": ["$etiquetas", []]}, "as": "e",
                                     "cond": {"$in": ["$$e", _lit(sorted(sens_et))]}}}, _lit(nuevas)]}
                    diff["etiquetas"] = _detalle("etiquetas", actuales, final, sens_et)
            elif nuevas != actuales:
                sets["etiquetas"] = _lit(nuevas)
                diff["etiquetas"] = _detalle("etiquetas", actuales, nuevas, sens_et)
        despues["etiquetas"] = nuevas
    # Campos propios: campo por campo. A y K también corrigen o vacían los de un campo que ya no está activo
    if body.extra is not None:
        activos = {c["clave"]: c for c in db.campos.find({} if adm else {"activo": True}, {"clave": 1, "sensible": 1})}
        poner_x, quitar_x = {}, []
        actual_x = antes.get("extra") or {}
        for k, v in body.extra.items():
            c = activos.get(k)
            if c is None:
                continue
            if c.get("sensible") and not adm:
                raise _prohibido("Su rol no puede cambiar ese campo", campo=f"extra.{k}")
            if _vacio(v):
                if k in actual_x:
                    if p_rol:
                        raise HTTPException(422, "Pida la corrección al administrador: su rol no puede vaciar un dato")
                    quitar_x.append(k)
            else:
                v = str(v)[:500] if not isinstance(v, (int, float, bool)) else v
                if actual_x.get(k) != v:
                    poner_x[k] = v
        if poner_x:
            etapas_extra.append({"$set": {"extra": {"$mergeObjects": [{"$ifNull": ["$extra", {}]}, _lit(poner_x)]}}})
        if quitar_x:
            etapas_extra.append({"$unset": [f"extra.{k}" for k in quitar_x]})
        if poner_x or quitar_x:
            diff["extra"] = {"antes": {k: ("(oculto)" if (activos[k].get("sensible")) else actual_x.get(k))
                                       for k in [*poner_x, *quitar_x]},
                             "despues": {k: ("(oculto)" if activos[k].get("sensible") else poner_x.get(k))
                                         for k in [*poner_x, *quitar_x]}}
    # Datos sensibles (1.3): con los sensibles activos, quien edita la ficha registra cualquier categoría, sin una
    # autorización por categoría (todas las personas de la base autorizaron el tratamiento de sus datos y las nuevas lo
    # aceptan antes de registrarse). Mientras la ficha diga «no» (o «revocada») no recibe datos sensibles: su «no» los
    # borró; si A corrige la autorización a «pendiente», cuenta como las demás, igual que en el resto del sistema. A
    # un menor de edad no se le registran (Ley 1581, art. 7), por ningún rol (y los que tenía se borran, abajo). Borrar un valor (null) es de A y K, que
    # lo hacen siempre, también con los sensibles apagados: borrar no es tratar un dato nuevo. P no vacía un dato,
    # como en los demás campos
    if body.sensibles is not None:
        solo_borrar = adm and all(_vacio(v) for v in body.sensibles.values())
        if not modelo.leer_ajustes(db).get("sensibles_activos") and not solo_borrar:
            raise HTTPException(422, "Los datos sensibles están desactivados")
        actual_s = antes.get("sensibles") or {}
        poner_s, quitar_s = {}, []
        for c, v in body.sensibles.items():
            if c not in modelo.SENSIBLES:
                raise HTTPException(422, "Categoría sensible desconocida")
            if _vacio(v) and not adm:
                if not _vacio(actual_s.get(c)):
                    raise HTTPException(422, "Pida la corrección al administrador: su rol no puede vaciar un dato")
                continue
            if not _vacio(v) and antes.get("consentimiento") == "no":
                raise HTTPException(422, "Esta persona no autorizó el tratamiento de sus datos: sus datos sensibles "
                                         "no se registran")
            if not _vacio(v) and (modelo.es_menor(antes) or modelo.es_menor(despues)):
                raise HTTPException(422, "Los datos sensibles de un menor de edad no se registran")
            if _vacio(v):
                quitar_s.append(c)
            elif v not in modelo.SENSIBLES[c]["valores"]:
                raise HTTPException(422, "Valor sensible no válido")
            else:
                poner_s[c] = v
        if poner_s:
            etapas_extra.append({"$set": {"sensibles": {"$mergeObjects": [{"$ifNull": ["$sensibles", {}]},
                                                                          _lit(poner_s)]}}})
        if quitar_s:
            etapas_extra.append({"$unset": [f"sensibles.{c}" for c in quitar_s]})
        if poner_s or quitar_s:
            diff["sensibles"] = {"categorias": sorted([*poner_s, *quitar_s]), "valores": "(oculto)"}
    # La ficha que queda de un menor de edad no guarda datos sensibles: se borran, como con un «no» (también los que
    # ya tenía), aunque la edad, la fecha o la TI lleguen en esta petición y los datos se hayan registrado antes
    guardados = sorted(c for c, v in (antes.get("sensibles") or {}).items() if v not in (None, ""))
    if guardados and modelo.es_menor(despues):
        etapas_extra.append({"$set": {"sensibles": _lit({})}})
        diff["sensibles"] = {"categorias": sorted({*guardados, *(diff.get("sensibles") or {}).get("categorias", [])}),
                             "valores": "(oculto)"}
    # Autorización por PATCH (crea un evento con las reglas de 1.6)
    evento = None
    if "consentimiento" in datos and datos["consentimiento"] is not None:
        estado = datos["consentimiento"]
        detalles = any(datos.get(k) for k in ("consentimiento_medio", "consentimiento_canales", "evidencia"))
        # La cédula de quien pidió la supresión: el «sí» es un evento nuevo aunque la ficha ya estuviera en «sí»
        if estado != (antes.get("consentimiento") or "pendiente") or detalles or diff.get("suprimida_forzada"):
            evento = validar_autorizacion(db, AutorizacionIn(
                estado=estado, medio=datos.get("consentimiento_medio"), canales=datos.get("consentimiento_canales") or [],
                evidencia=datos.get("evidencia"), mayor_declarado=bool(datos.get("mayor_declarado")),
                fecha_declarada=datos.get("consentimiento_fecha") if not adm else None), quien,
                antes.get("consentimiento"))
    claves_avance = modelo.completados(antes, despues)
    if evento and evento["estado"] == "si" and antes.get("consentimiento") != "si":
        claves_avance = list(dict.fromkeys([*claves_avance, "autorizacion"]))
    etapas: list[dict] = []
    # El barrio o la dirección (de ella sale la ubicación) de una persona que P no veía: moverla no le da su tipo
    if p_rol and ("lugar_id" in diff or "direccion" in diff):
        sets.update(reubicada(db, quien, antes))
    if candidatos:
        sets["alternos"] = expr_alternos(candidatos)
    if procedencia:
        sets["procedencia"] = {"$mergeObjects": [{"$ifNull": ["$procedencia", {}]}, _lit(procedencia)]}
    if sets:
        etapas.append({"$set": sets})
    etapas += etapas_tel + etapas_v + etapas_extra
    hubo = bool(etapas) or evento is not None or ("consentimiento_fecha" in datos and adm)
    if hubo:
        etapas.append(etapa_avance(claves_avance, quien))
        etapas.append(etapa_actualizado(quien))
        if not escribir(db, pid, etapas, condiciones):
            if "cedula" in sets:
                actual = (db.personas.find_one({"_id": pid}, {"cedula": 1}) or {}).get("cedula")
                if actual and actual != antes.get("cedula"):
                    raise HTTPException(409, {"mensaje": "Otra persona registró una cédula en esta ficha mientras "
                                              "usted editaba", "codigo": "cambiada", "campos": ["cedula"],
                                              "valores_actuales": {"cedula": actual if adm else
                                                                   acceso.enmascarar_cedula(actual)}})
            raise _cambiada(db, pid, base, quien)
    if evento is not None:
        registrar_autorizacion(db, pid, quien, evento)
    if "consentimiento_fecha" in datos and adm:
        db.personas.update_one({"_id": pid}, {"$set": {"consentimiento_fecha": datos["consentimiento_fecha"] or None}})
        diff["consentimiento_fecha"] = {"antes": antes.get("consentimiento_fecha"),
                                        "despues": datos["consentimiento_fecha"] or None}
    if "direccion" in diff or "lugar_id" in diff:
        georreferenciar_y_punto(db, [pid])
    if "cedula" in diff:
        if adm and body.tomar_anterior and despues.get("cedula"):
            liberar_cedula_anterior(db, quien, despues["cedula"], pid)
        bd.cerrar_coincidencias_imposibles(db, [pid])
    if hubo:
        bd.recalcular_completitud(db, [pid])
    if diff:
        campos = sorted({CANONICO.get(k, k) for k in diff if k not in ("motivo_cambio_cedula", "suprimida_forzada")})
        bd.auditar(db, quien, "editar", "persona", pid, diff, campos=campos, completados=claves_avance)
    return ficha_respuesta(db, quien, pid, avisos_op)


# ───────────────────────────── Alta (2.4) ─────────────────────────────

class NuevaPersona(PersonaIn):
    nombre: str = Field(..., min_length=3, max_length=160)
    telefonos: list[str] | None = Field(None, max_length=10)
    forzar: bool = False
    forzar_suprimida: bool = False
    reunion_id: int | None = None
    autorizacion: AutorizacionIn | None = None
    # Los líderes que la trajeron (ids de fichas marcadas como líder o concejal): A, K y P con `lideres.asignar`
    # (app/api/lideres.py)
    lideres: list[int] | None = Field(None, max_length=10)


def _por_cedula(db: Database, cedula: str | None, prefijo: str | None, excluir: int | None) -> list[tuple[dict, float]]:
    """Parecidas solo por la cédula, sin nombre (el alta mientras se escribe el documento): la misma cédula (actual o
    anterior) primero y, con `prefijo` (solo A y K), las que empiezan por esos dígitos. Puntaje 1 la exacta y 0,5 las
    que solo empiezan igual."""
    o: list[dict] = []
    if cedula:
        o += [{"cedula": cedula}, {"cedulas_anteriores": cedula}]
    if prefijo:
        o.append({"cedula": {"$regex": f"^{re.escape(prefijo)}"}})
    if not o:
        return []
    cand = db.personas.find({**bd.ACTIVA, "_id": {"$ne": excluir}, "$or": o}, proyeccion.CAMPOS_PARA_FILA) \
        .sort("cedula", ASCENDING).limit(40)
    out = [(c, 1.0 if cedula and (c.get("cedula") == cedula or cedula in (c.get("cedulas_anteriores") or [])) else 0.5)
           for c in cand]
    out.sort(key=lambda x: (-x[1], str(x[0].get("cedula") or "")))
    return out[:8]


def _parecidas(db: Database, nombre: str, telefonos: list[str] | None = None, cedula: str | None = None,
               excluir: int | None = None, estricta: bool = False,
               prefijo: str | None = None) -> list[tuple[dict, float]]:
    """Fichas parecidas (2.4): candidatas por clave fonética, por cualquiera de sus números, por la cédula (actual o
    anterior; con `prefijo`, también las que empiezan por esos dígitos) o por la palabra más rara del nombre; puntaje
    con `ComparadorNombres`. Corte: 0,80, o mismo teléfono y 0,60; la misma cédula entra siempre y una que empieza
    igual, con un nombre parecido (0,60). Sin nombre, solo por la cédula (`_por_cedula`). Con `estricta` (el
    asistente), a quien no autorizó solo lo trae el nombre (0,80): que coincida en un número diría que ese número es
    suyo."""
    toks = tx.tokens_nombre(nombre)
    if not toks:
        return [] if estricta else _por_cedula(db, cedula, prefijo, excluir)
    n = tx.nombre_norm(nombre)
    claves = modelo.claves_foneticas(nombre)
    nums = [t for t in telefonos or [] if t]
    raro = max(toks, key=len)
    o: list[dict] = [{"nombre_fon": {"$in": claves}}, {"nombre_norm": {"$regex": re.escape(raro)}}]
    por_numero: list[dict] = []
    if nums:
        por_numero += [{"telefonos.numero": {"$in": nums}}, {"telefono": {"$in": nums}}, {"telefono2": {"$in": nums}}]
    if cedula:
        por_numero += [{"cedula": cedula}, {"cedulas_anteriores": cedula}]
    if prefijo and not estricta:
        por_numero.append({"cedula": {"$regex": f"^{re.escape(prefijo)}"}})
    if por_numero and estricta:
        o.append({"$or": por_numero, "consentimiento": {"$ne": "no"}})
    else:
        o += por_numero
    cand = list(db.personas.find({**bd.ACTIVA, "_id": {"$ne": excluir}, "$or": o}, proyeccion.CAMPOS_PARA_FILA).limit(400))
    comp = ComparadorNombres([tx.tokens_nombre(c.get("nombre")) for c in cand] + [toks])
    out = []
    for c in cand:
        s = comp.puntaje(toks, tx.tokens_nombre(c.get("nombre")))[0]
        s = max(s, fuzz.token_set_ratio(n, c.get("nombre_norm") or "") / 100 * 0.95)
        if estricta and c.get("consentimiento") == "no":
            if s >= 0.80:
                out.append((c, s))
            continue
        mismo_tel = bool(set(nums) & {t.get("numero") for t in modelo.telefonos_de(c)})
        misma_cedula = bool(cedula and (c.get("cedula") == cedula or cedula in (c.get("cedulas_anteriores") or [])))
        empieza = bool(prefijo and str(c.get("cedula") or "").startswith(prefijo))
        if misma_cedula:
            out.append((c, max(s, 1.0)))
        elif s >= 0.80 or (mismo_tel and s >= 0.60) or (empieza and s >= 0.60):
            out.append((c, s))
    out.sort(key=lambda x: -x[1])
    return out[:8]


def filas_parecidas(db: Database, quien: Quien, encontradas: list[tuple[dict, float]], cedula: str | None,
                    prefijo: str | None = None) -> list[dict]:
    """Las parecidas como filas del rol, con `parecido` (0-100) y cómo coincide la cédula escrita: `coincide_cedula`
    «exacta» (la misma, o una anterior de esa ficha) o «inicio» (empieza por lo escrito: el número puede estar
    incompleto), y `cedula_distinta` si tiene otra que no empieza igual (es otra persona)."""
    acceso.registrar_lecturas(db, quien, [c["_id"] for c, _ in encontradas])
    ctx = proyeccion.contexto(db)
    filas = proyeccion.filas_para(quien, [proyeccion.fila_completa(c, ctx) for c, _ in encontradas])
    for f, (c, s) in zip(filas, encontradas):
        suya = c.get("cedula")
        exacta = bool(cedula and (suya == cedula or cedula in (c.get("cedulas_anteriores") or [])))
        inicio = bool(not exacta and prefijo and suya and str(suya).startswith(prefijo))
        f["parecido"] = round(min(s, 1.0) * 100)
        f["tiene_cedula"] = bool(suya)
        f["coincide_cedula"] = "exacta" if exacta else "inicio" if inicio else None
        f["cedula_distinta"] = bool(cedula and suya and not exacta and not inicio)
    return filas


def _reunion_permitida(db: Database, rid: int | None, quien: Quien) -> dict | None:
    if not rid:
        return None
    reu = db.reuniones.find_one({"_id": rid})
    if reu is None:
        raise HTTPException(422, "La reunión no existe")
    if not quien.administra and reu.get("creado_por_uid") != quien.uid and not reu.get("abierta_a_equipo"):
        raise _prohibido("Esa reunión no es suya ni está abierta al equipo")
    return reu


def _alta_simultanea(db: Database, doc: dict) -> None:
    """Altas de los últimos 10 minutos con la misma clave fonética y el mismo teléfono o lugar → coincidencia."""
    claves = doc.get("nombre_fon") or []
    o = []
    nums = [t["numero"] for t in doc.get("telefonos") or []]
    if nums:
        o.append({"telefonos.numero": {"$in": nums}})
    if doc.get("lugar_id") is not None:
        o.append({"lugar_id": doc["lugar_id"]})
    if not claves or not o:
        return
    limite = (datetime.now(timezone.utc) - timedelta(minutes=10)).replace(microsecond=0).isoformat()
    otros = db.personas.find({**bd.ACTIVA, "_id": {"$ne": doc["_id"]}, "creado_en": {"$gte": limite},
                              "nombre_fon": {"$in": claves}, "$or": o}, {"_id": 1}).limit(5)
    for x in otros:
        a, b = sorted((x["_id"], doc["_id"]))
        cid = bd.siguiente_id(db, "coincidencias")
        db.coincidencias.update_one({"persona_id": a, "candidato_id": b}, {"$setOnInsert": {
            "_id": cid, "persona_id": a, "candidato_id": b, "puntaje": None, "estado": "pendiente",
            "motivo": "alta_simultanea", "detalle": "Altas parecidas en menos de 10 minutos", "creado_en": bd.ahora()}},
            upsert=True)


@r.post("/personas", status_code=201)
def crear(body: NuevaPersona, request: Request, db: Database = Depends(obtener_db),
          quien: Quien = Depends(requiere("personas.crear"))):
    previa = _idempotente(db, quien, request)
    if previa is not None:
        return previa
    p_rol = _es_planillero(quien)
    adm = quien.administra
    datos = body.model_dump(exclude_unset=True)
    if p_rol:
        for k in VEDADOS_P:
            if k in datos:
                raise _prohibido(f"Su rol no puede cambiar «{k}»", campo=k)
    # El tipo, con `personas.tipo`. Al registrar no hay zona que revisar (la persona es nueva y es suya) y un «no» no
    # quita nada
    tipos = [t for t in modelo.TIPOS_PERSONA if t in datos]
    if tipos and not adm and not quien.puede("personas.tipo"):
        raise _prohibido(f"Su rol no puede cambiar «{tipos[0]}»", campo=tipos[0])
    hoy = modelo.hoy_local()
    doc_datos: dict = {}
    for k in SIMPLES:
        if k in datos:
            v = _limpiar_simple(k, datos[k])
            if v is not None:
                doc_datos[k] = v
    tipo = datos.get("tipo_documento")
    cedula = validar_documento(datos.get("cedula"), tipo)
    if cedula and not tipo:
        tipo = "CC"
    nums = list(dict.fromkeys([*numeros(datos.get("telefono")), *numeros(datos.get("telefono2")),
                               *(n for t in body.telefonos or [] for n in numeros(t))]))
    previo = {**doc_datos, "tipo_documento": tipo, "creado_en": bd.ahora()}
    if p_rol and (tipo == "TI" or modelo.es_menor(previo, hoy)):
        raise HTTPException(422, "No se registran menores de edad")
    cedula_ocupada(db, cedula)
    if es_suprimida(db, cedula, doc_datos.get("nombre"), nums):
        if not (adm and body.forzar_suprimida and body.autorizacion and body.autorizacion.estado == "si"):
            raise HTTPException(409, dict(SUPRIMIDA))
    lg = db.lugares.find_one({"_id": body.lugar_id}, {"zona": 1}) if body.lugar_id else None
    if body.lugar_id and lg is None:
        raise HTTPException(422, "Lugar no existe")
    reunion = _reunion_permitida(db, body.reunion_id, quien)
    if body.lideres and not (adm or quien.puede("lideres.asignar")):
        raise _prohibido("Su rol no puede cambiar «lideres»", campo="lideres")
    evento = validar_autorizacion(db, body.autorizacion, quien) if body.autorizacion else None
    if not body.forzar:
        encontradas = _parecidas(db, doc_datos["nombre"], nums, cedula)
        if encontradas:
            raise HTTPException(409, {"mensaje": "Ya hay personas parecidas", "codigo": "parecidas",
                                      "parecidas": filas_parecidas(db, quien, encontradas, cedula)})
    fuente = "reunion" if reunion else "manual"
    ts = bd.ahora()
    doc = bd.nueva_persona(db, doc_datos, fuente)
    fuente_tel = "reunion" if reunion else "panel"
    tels = [modelo.telefono_nuevo(n, fuente_tel, hoy.isoformat(), agregado_por=quien.uid) for n in nums]
    doc.update({"telefonos": tels, **modelo.derivar_telefonos(tels), "tipo_documento": tipo, "cedula": cedula,
                "cedula_origen": "panel" if cedula else None, "cedula_verificada": bool(doc_datos.get("cedula_verificada")),
                "creado_por": autor(quien), "actualizado_por": {**autor(quien), "ts": ts},
                "nombre_fon": modelo.claves_foneticas(doc["nombre"]), "abordaje": None, "abordaje_seq": 0,
                "situacion": None, "requiere_actualizacion": None, "en_curso": None})
    if doc.get("edad") is not None:
        doc["edad_ref"] = hoy.isoformat()
    doc.update(modelo.calcular_nac(doc, hoy))
    v = cambios_votacion(db, {**{k: datos[k] for k in VOTACION_ENTRADA if k in datos},
                              "mesa_libre": datos.get("mesa_libre")}, quien)
    if v:
        doc["votacion"] = v
        doc.update(modelo.derivar_votacion(v))
    # Los tipos solo si se marcaron (un «no» por defecto no impide que una importación los marque después)
    procedencia = {k: {"fuente": "panel", "ts": ts, "uid": quien.uid}
                   for k in modelo.CAMPOS_PROCEDENCIA if not _vacio(doc.get(k))}
    procedencia.update({k: {"fuente": "panel", "ts": ts, "uid": quien.uid}
                        for k in modelo.TIPOS_PERSONA if doc.get(k)})
    doc["procedencia"] = procedencia
    if body.etiquetas:
        validas = {e["_id"] for e in db.etiquetas.find({}, {"_id": 1})}
        sens = proyeccion.etiquetas_sensibles(db)
        if p_rol and set(body.etiquetas) & sens:
            raise _prohibido("Su rol no puede usar esa etiqueta", campo="etiquetas")
        doc["etiquetas"] = [e for e in dict.fromkeys(body.etiquetas) if e in validas]
    if body.extra:
        activos = {c["clave"]: c for c in db.campos.find({"activo": True}, {"clave": 1, "sensible": 1})}
        extra = {}
        for k, x in body.extra.items():
            if k in activos and not _vacio(x):
                if activos[k].get("sensible") and not adm:
                    raise _prohibido("Su rol no puede cambiar ese campo", campo=f"extra.{k}")
                extra[k] = str(x)[:500] if not isinstance(x, (int, float, bool)) else x
        doc["extra"] = extra
    # Los líderes se validan al final, después de todo lo que no depende de ellos (las parecidas, la votación, las
    # etiquetas): si no, que el alta siga de largo hasta otro 409 o 422 en vez del 422 genérico diría sin costo si un id
    # es un líder o concejal. Así, un id que pasa registra a la persona. Salen con su nombre en la respuesta: cuentan
    # en el presupuesto diario de P (como en `lideres.candidatos`)
    lideres = []
    if body.lideres:
        from .lideres import exigir_lider  # aquí: lideres usa este módulo
        lideres = [exigir_lider(db, lid, None, quien) for lid in dict.fromkeys(body.lideres)]
        acceso.registrar_lecturas(db, quien, [l["_id"] for l in lideres])
    if reunion:
        doc["asistencias"] = [{"reunion_id": reunion["_id"], "rol": None, "nota": None, "creado_en": ts}]
        doc["ultimo_contacto"] = reunion["fecha"]
        doc["reunion_origen"] = reunion["_id"]  # la reunión donde se registró (cuenta como persona nueva de esa reunión)
    if lideres:
        doc["lideres"] = [{"id": l["_id"], "asignado_en": ts, "asignado_por": quien.usuario, "asignado_por_uid": quien.uid}
                          for l in lideres]
    if lg:  # barrio o vereda elegido a mano: georreferenciar lo conserva y toma su punto (o el de la placa)
        doc.update({"lugar_id": lg["_id"], "zona": lg["zona"], "geo_manual": "lugar"})
    completados = modelo.completados(None, doc)
    doc["avance"] = {k: {"uid": quien.uid, "ts": ts} for k in completados}
    try:
        db.personas.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, {"mensaje": "La cédula ya pertenece a otra ficha", "codigo": "cedula_ocupada"}) from None
    pid = doc["_id"]
    georreferenciar_y_punto(db, [pid])
    if evento:
        registrar_autorizacion(db, pid, quien, evento)
        if evento["estado"] == "si":
            db.personas.update_one({"_id": pid, "avance.autorizacion": None},
                                   {"$set": {"avance.autorizacion": {"uid": quien.uid, "ts": ts}}})
            completados.append("autorizacion")
    bd.recalcular_completitud(db, [pid])
    if reunion:
        from . import acercamientos as ac
        ac.crear_automatico(db, pid, reunion, quien)
    _alta_simultanea(db, {**doc, "_id": pid})
    bd.auditar(db, quien, "crear", "persona", pid, {"fuente": fuente, "reunion_id": body.reunion_id},
               campos=sorted({CANONICO.get(k, k) for k in [*doc_datos, *(["cedula"] if cedula else []),
                                                           *(["telefono"] if nums else []), *(["puesto"] if v else []),
                                                           *(["lideres"] if lideres else [])]}),
               completados=completados, reunion=reunion["_id"] if reunion else None)
    return _guardar_idem(db, quien, request, 201, ficha_respuesta(db, quien, pid), pid)


@r.get("/parecidas")
def parecidas_alta(nombre: str = Query("", max_length=160), cedula: str | None = Query(None, max_length=20),
                   telefono: str | None = Query(None, max_length=60), estricta: int = 0,
                   db: Database = Depends(obtener_db),
                   quien: Quien = Depends(requiere("personas.parecidas", limitar=True))):
    """Búsqueda en vivo del alta (7.6): filas del rol, por el nombre (3 letras o más) o por la cédula aunque no se haya
    escrito el nombre. La misma cédula, para todos; las que empiezan por lo escrito (5 dígitos o más, mientras se
    escribe el número), solo para A y K: P no recorre la base por partes de un número. `estricta`: la del asistente
    (ver `_parecidas`)."""
    digitos = re.sub(r"\D", "", cedula or "")
    c = tx.cedula(digitos) or None
    prefijo = digitos if quien.administra and not estricta and 5 <= len(digitos) <= 11 else None
    if len(tx.nombre_norm(nombre)) < 3:
        if estricta or not (c or prefijo):
            return []
        nombre = ""
    return filas_parecidas(db, quien, _parecidas(db, nombre, tx.telefonos(telefono) if telefono else [], c,
                                                 estricta=bool(estricta), prefijo=prefijo), c, prefijo)


@r.get("/personas/{pid}/parecidas")
def parecidas(pid: int, estricta: int = 0, db: Database = Depends(obtener_db),
              quien: Quien = Depends(requiere("personas.parecidas", limitar=True))):
    p = proyeccion.cargar(db, pid)
    nums, cedula = [t.get("numero") for t in modelo.telefonos_de(p)], p.get("cedula")
    if estricta and p.get("consentimiento") == "no":  # el asistente: de quien no autorizó, solo su nombre
        nums, cedula = [], None
    return filas_parecidas(db, quien, _parecidas(db, p["nombre"], nums, cedula, pid, estricta=bool(estricta)), cedula)


# ───────────────────────────── Cédulas anteriores (A y K) ─────────────────────────────

class CedulaAnteriorIn(BaseModel):
    cedula: str = Field(..., min_length=1, max_length=20)


@r.post("/personas/{pid}/cedulas-anteriores/quitar")
def quitar_cedula_anterior(pid: int, body: CedulaAnteriorIn, db: Database = Depends(obtener_db),
                           quien: Quien = Depends(requiere("admin"))):
    """A y K quitan una cédula anterior que no es de esta persona (una digitación errada): deja de ocupar el número y
    una importación ya no la busca por ella. La cédula va en el cuerpo, no en la ruta: la ruta queda en los registros
    del borde de Railway. Queda en la auditoría, enmascarada."""
    p = proyeccion.persona_activa(db, pid, {"cedulas_anteriores": 1})
    cedula = body.cedula.strip()
    if cedula not in (p.get("cedulas_anteriores") or []):
        raise HTTPException(404, "Esa cédula no está entre las anteriores de la ficha")
    escribir(db, pid, [etapa_sin_anterior(cedula), etapa_actualizado(quien)])
    bd.auditar(db, quien, "quitar_cedula_anterior", "persona", pid, {"cedula": acceso.enmascarar_cedula(cedula)},
               campos=["cedula"])
    return ficha_respuesta(db, quien, pid)


# ───────────────────────────── Teléfonos ─────────────────────────────

class TelefonoIn(BaseModel):
    numero: str = Field(..., min_length=7, max_length=120)
    whatsapp: bool | None = None
    confirmado: bool = False
    principal: bool = False
    anterior_no_usa: bool = False
    nota: str | None = Field(None, max_length=300)


@r.post("/personas/{pid}/telefonos")
def agregar_telefono(pid: int, body: TelefonoIn, request: Request, db: Database = Depends(obtener_db),
                     quien: Quien = Depends(requiere("personas.telefonos"))):
    previa = _idempotente(db, quien, request)
    if previa is not None:
        return previa
    p = proyeccion.persona_activa(db, pid)
    exigir_ficha_consultor(db, p, quien)
    proyeccion.exigir_tratable(p, quien, "telefonos")
    nums = numeros(body.numero)
    consultor = _es_consultor(quien)
    # El que dicta el titular al consultor entra confirmado; en el panel, «sin verificar» salvo que lo confirme
    estado = "confirmado" if (consultor or body.confirmado) else "sin_verificar"
    anterior = p.get("telefono")
    etapas = etapas_telefonos(nums, quien, "consultor" if consultor else "panel", estado=estado, forzar=estado == "confirmado",
                              whatsapp=body.whatsapp, nota=body.nota, posicion=0 if body.principal else None)
    if body.principal and body.anterior_no_usa and anterior and anterior not in nums:
        etapas = modelo.expr_estado_telefono(anterior, {"estado": "no_usa", "estado_por": quien.uid,
                                                         "estado_en": bd.ahora()})[:-1] + etapas
    antes_tel = modelo.tiene_dato(p, "telefono")
    completados = [] if antes_tel else ["telefono"]
    escribir(db, pid, [*etapas, etapa_avance(completados, quien), etapa_actualizado(quien)])
    bd.recalcular_completitud(db, [pid])
    bd.auditar(db, quien, "telefono_agregar", "persona", pid,
               {"numeros": [acceso.enmascarar_telefono(n) for n in nums], "principal": body.principal},
               campos=["telefono"], completados=completados)
    return _guardar_idem(db, quien, request, 200, ficha_respuesta(db, quien, pid), pid)


class TelefonoCambio(BaseModel):
    estado: Literal["sin_verificar", "confirmado", "no_usa", "equivocado", "inexistente"] | None = None
    whatsapp: bool | None = None
    no_contactar: bool | None = None
    nota: str | None = Field(None, max_length=300)


def _tiene_numero(p: dict, numero: str) -> bool:
    return any(t.get("numero") == numero for t in modelo.telefonos_de(p))


@r.patch("/personas/{pid}/telefonos/{numero}")
def cambiar_telefono(pid: int, numero: str, body: TelefonoCambio, db: Database = Depends(obtener_db),
                     quien: Quien = Depends(requiere("personas.telefonos"))):
    p = proyeccion.persona_activa(db, pid)
    exigir_ficha_consultor(db, p, quien)
    proyeccion.exigir_tratable(p, quien, "telefonos")
    if not _tiene_numero(p, numero) or (_es_consultor(quien) and numero not in
                                        [t.get("numero") for t in modelo.usables(modelo.telefonos_de(p))]):
        raise HTTPException(404, "Ese número no está en la ficha")
    cambios = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k == "nota"}
    if not cambios:
        return ficha_respuesta(db, quien, pid)
    cambios.update(estado_por=quien.uid, estado_en=bd.ahora())
    etapas = modelo.expr_estado_telefono(numero, cambios) + [etapa_sin_telefono(), etapa_actualizado(quien)]
    escribir(db, pid, etapas)
    bd.recalcular_completitud(db, [pid])
    bd.auditar(db, quien, "telefono_estado", "persona", pid,
               {"numero": acceso.enmascarar_telefono(numero), **{k: v for k, v in cambios.items()
                                                                 if k in ("estado", "whatsapp", "no_contactar")}},
               campos=["telefono"], estado=cambios.get("estado"))
    return ficha_respuesta(db, quien, pid)


@r.post("/personas/{pid}/telefonos/{numero}/principal")
def hacer_principal(pid: int, numero: str, db: Database = Depends(obtener_db),
                    quien: Quien = Depends(requiere("personas.editar"))):
    p = proyeccion.persona_activa(db, pid)
    proyeccion.exigir_tratable(p, quien, "telefonos")
    t = next((t for t in modelo.telefonos_de(p) if t.get("numero") == numero), None)
    if t is None:
        raise HTTPException(404, "Ese número no está en la ficha")
    if not modelo.es_usable(t):
        raise HTTPException(422, "Ese número no se puede usar: márquelo como confirmado primero")
    escribir(db, pid, [*modelo.expr_principal(numero), etapa_actualizado(quien)])
    bd.auditar(db, quien, "telefono_principal", "persona", pid, {"numero": acceso.enmascarar_telefono(numero)},
               campos=["telefono"])
    return ficha_respuesta(db, quien, pid)


@r.delete("/personas/{pid}/telefonos/{numero}")
def retirar_telefono(pid: int, numero: str, db: Database = Depends(obtener_db),
                     quien: Quien = Depends(requiere("admin"))):
    """Ningún número se borra: el administrador lo marca «retirado» y una importación no lo reactiva."""
    p = proyeccion.persona_activa(db, pid)
    if not _tiene_numero(p, numero):
        raise HTTPException(404, "Ese número no está en la ficha")
    escribir(db, pid, [*modelo.expr_estado_telefono(numero, {"estado": "retirado", "estado_por": quien.uid,
                                                            "estado_en": bd.ahora()}), etapa_actualizado(quien)])
    bd.recalcular_completitud(db, [pid])
    bd.auditar(db, quien, "telefono_retirar", "persona", pid, {"numero": acceso.enmascarar_telefono(numero)},
               campos=["telefono"])
    return ficha_respuesta(db, quien, pid)


class CorreccionTelefonoIn(BaseModel):
    anterior: str = Field(..., min_length=7, max_length=40)  # el mal escrito, tal como está en la ficha
    numero: str = Field(..., min_length=7, max_length=40)


def expr_corregir_telefono(viejo: str, nuevo: str, quien: Quien) -> list[dict]:
    """Pipeline de «Corregir número»: el número nuevo toma el lugar del viejo con su WhatsApp, su nota, su «no
    contactar» y su estado (si no era usable, vuelve a «sin verificar»: lo malo era la digitación). El viejo queda al
    final, «retirado», con sus fuentes: así una importación que lo traiga no lo reactiva. Deriva telefono y telefono2."""
    ts, hoy = bd.ahora(), modelo.hoy_local().isoformat()
    es_viejo = {"$eq": ["$$t.numero", _lit(viejo)]}
    usable = {"$in": [{"$ifNull": ["$$t.estado", "sin_verificar"]}, sorted(modelo.USABLES)]}
    corregido = {"$mergeObjects": ["$$t", _lit({
        "numero": nuevo, "tipo": modelo.tipo_telefono(nuevo), "fuentes": ["panel"], "primera_vez": hoy,
        "ultima_vez": hoy, "agregado_por": quien.uid, "estado_por": quien.uid, "estado_en": ts}),
        {"estado": {"$cond": [usable, {"$ifNull": ["$$t.estado", "sin_verificar"]}, "sin_verificar"]}}]}
    retirado = {"$mergeObjects": ["$$t", _lit({"estado": "retirado", "estado_por": quien.uid, "estado_en": ts})]}
    return [{"$set": {"telefonos": {"$let": {"vars": {"a": modelo.TELS_ACTUALES}, "in": {"$concatArrays": [
        {"$map": {"input": "$$a", "as": "t", "in": {"$cond": [es_viejo, corregido, "$$t"]}}},
        {"$map": {"input": {"$filter": {"input": "$$a", "as": "t", "cond": es_viejo}}, "as": "t", "in": retirado}}]}}}}},
        modelo.ETAPA_DERIVAR_TELEFONOS]


@r.post("/personas/{pid}/telefonos/corregir")
def corregir_telefono(pid: int, body: CorreccionTelefonoIn, db: Database = Depends(obtener_db),
                      quien: Quien = Depends(requiere("admin"))):
    """A y K corrigen los dígitos de un número mal escrito (`expr_corregir_telefono`). El formato se valida como
    siempre; un número que ya está en la ficha se maneja desde su menú (409). Los dos números van en el cuerpo, no en
    la ruta: la ruta queda en los registros del borde de Railway."""
    numero = body.anterior.strip()
    p = proyeccion.persona_activa(db, pid)
    if not _tiene_numero(p, numero):
        raise HTTPException(404, "Ese número no está en la ficha")
    nums = numeros(body.numero)
    if len(nums) != 1:
        raise HTTPException(422, "Escriba un solo número")
    nuevo = nums[0]
    if nuevo == numero:
        return ficha_respuesta(db, quien, pid)
    ya_esta = HTTPException(409, "Ese número ya está en la ficha: use su menú")
    if _tiene_numero(p, nuevo):
        raise ya_esta
    etapas = [*expr_corregir_telefono(numero, nuevo, quien), etapa_sin_telefono(), etapa_actualizado(quien)]
    if not escribir(db, pid, etapas, [{"telefonos.numero": {"$ne": nuevo}}]):
        raise ya_esta
    bd.recalcular_completitud(db, [pid])
    bd.auditar(db, quien, "telefono_corregir", "persona", pid,
               {"antes": acceso.enmascarar_telefono(numero), "despues": acceso.enmascarar_telefono(nuevo)},
               campos=["telefono"])
    return ficha_respuesta(db, quien, pid)


# ───────────────────────────── Seguimiento ─────────────────────────────

class DuplicadoIn(BaseModel):
    con_id: int
    nota: str | None = Field(None, max_length=500)


@r.post("/personas/{pid}/duplicado")
def reportar_duplicado(pid: int, body: DuplicadoIn, request: Request, db: Database = Depends(obtener_db),
                       quien: Quien = Depends(requiere("personas.duplicado"))):
    previa = _idempotente(db, quien, request)
    if previa is not None:
        return previa
    p = proyeccion.persona_activa(db, pid)
    proyeccion.exigir_tratable(p, quien, "duplicado")
    if body.con_id == pid or db.personas.count_documents({"_id": body.con_id, **bd.ACTIVA}, limit=1) == 0:
        raise HTTPException(404, "La otra ficha no existe")
    a, b = sorted((pid, body.con_id))
    nuevo = bd.siguiente_id(db, "coincidencias")
    db.coincidencias.update_one({"persona_id": a, "candidato_id": b}, {"$setOnInsert": {
        "_id": nuevo, "persona_id": a, "candidato_id": b, "puntaje": None, "estado": "pendiente", "motivo": "reporte",
        "detalle": (body.nota or "").strip() or None, "creado_por": autor(quien), "creado_en": bd.ahora()}}, upsert=True)
    c = db.coincidencias.find_one({"persona_id": a, "candidato_id": b}, {"_id": 1})
    bd.auditar(db, quien, "reportar_duplicado", "persona", pid, {"coincidencia_id": c["_id"], "con_id": body.con_id})
    return _guardar_idem(db, quien, request, 200, {"id": c["_id"]}, pid)


class ActualizacionIn(BaseModel):
    nota: str | None = Field(None, max_length=1000)
    pedir: bool = False  # A: pide una actualización (motivo «administrador»)


@r.post("/personas/{pid}/actualizacion")
def marcar_atendido(pid: int, body: ActualizacionIn, db: Database = Depends(obtener_db),
                    quien: Quien = Depends(requiere("personas.editar"))):
    """«Marcar como atendido»: la única vía que borra `requiere_actualizacion` (1.7). A también puede pedir una."""
    p = proyeccion.persona_activa(db, pid)
    proyeccion.exigir_tratable(p, quien, "editar")
    if body.pedir:
        if not quien.administra:
            raise _prohibido()
        escribir(db, pid, [etapa_requiere("administrador", quien, body.nota, solo_si_falta=False), etapa_actualizado(quien)])
        bd.auditar(db, quien, "pedir_actualizacion", "persona", pid, {"nota": body.nota})
        return ficha_respuesta(db, quien, pid)
    previo = p.get("requiere_actualizacion")
    if not previo:
        return ficha_respuesta(db, quien, pid)
    escribir(db, pid, [{"$set": {"requiere_actualizacion": None}}, etapa_actualizado(quien)])
    bd.auditar(db, quien, "actualizacion_atendida", "persona", pid,
               {"motivo": previo.get("motivo"), "pedida_por": previo.get("usuario"), "nota": body.nota},
               campos=["requiere_actualizacion"])
    return ficha_respuesta(db, quien, pid)


class SituacionIn(BaseModel):
    estado: Literal["activa", "fallecida", "no_reside"]
    confirmar: bool = False


def etapa_situacion(estado: str, quien: Quien | None, fuente: str, confirmada: bool = False) -> dict:
    valor = {"estado": estado, "confirmada": confirmada, "reportado_por": autor(quien) if quien else None,
             "ts": bd.ahora(), "fuente": fuente}
    return {"$set": {"situacion": _lit(valor), "en_curso": None}}


@r.post("/personas/{pid}/situacion")
def situacion(pid: int, body: SituacionIn, db: Database = Depends(obtener_db),
              quien: Quien = Depends(requiere("personas.situacion"))):
    """P y C reportan (sin confirmar); A confirma o revierte. La persona sale de colas y listas sin borrar nada."""
    p = proyeccion.persona_activa(db, pid)
    exigir_ficha_consultor(db, p, quien)
    proyeccion.exigir_tratable(p, quien, "situacion")
    if not quien.administra and (body.estado == "activa" or body.confirmar):
        raise _prohibido("Solo el administrador confirma o revierte una situación")
    escribir(db, pid, [etapa_situacion(body.estado, quien, "panel", confirmada=quien.administra and
                                       (body.confirmar or body.estado == "activa")), etapa_actualizado(quien)])
    bd.auditar(db, quien, "situacion", "persona", pid, {"confirmada": body.confirmar}, campos=["situacion"],
               estado=body.estado)
    return ficha_respuesta(db, quien, pid)


class NoDisponibleIn(BaseModel):
    campo: Literal["cedula", "telefono", "mesa", "puesto", "edad", "sexo"]
    motivo: Literal["no_la_dio", "no_tiene", "no_sabe"] | None = None
    quitar: bool = False


@r.post("/personas/{pid}/no-disponible")
def no_disponible(pid: int, body: NoDisponibleIn, db: Database = Depends(obtener_db),
                  quien: Quien = Depends(requiere("personas.no_disponible"))):
    """«No lo tiene / No sabe / No la dio»: saca el campo de `faltan` y de las listas durante `dias_reintento_dato`."""
    p = proyeccion.persona_activa(db, pid)
    exigir_ficha_consultor(db, p, quien)
    proyeccion.exigir_tratable(p, quien, "no_disponible")
    if _es_consultor(quien) and body.campo not in ("cedula", "puesto", "mesa"):
        raise _prohibido("Su rol solo marca la cédula, el puesto y la mesa", campo=body.campo)
    if body.quitar:
        etapa = {"$unset": [f"no_disponible.{body.campo}"]}
    else:
        if body.motivo is None:
            raise HTTPException(422, "Elija el motivo")
        marca = {"motivo": body.motivo, "uid": quien.uid, "ts": bd.ahora()}
        etapa = {"$set": {"no_disponible": {"$mergeObjects": [{"$ifNull": ["$no_disponible", {}]},
                                                              _lit({body.campo: marca})]}}}
    escribir(db, pid, [etapa, etapa_actualizado(quien)])
    bd.auditar(db, quien, "no_disponible", "persona", pid, {"campo": body.campo, "motivo": body.motivo,
                                                            "quitar": body.quitar}, campos=[body.campo])
    return ficha_respuesta(db, quien, pid)


# ───────────────────────────── Notas y ubicación ─────────────────────────────

class NotaIn(BaseModel):
    texto: str = Field(..., min_length=1, max_length=4000)
    reunion_id: int | None = None


@r.post("/personas/{pid}/notas", status_code=201)
def nota(pid: int, body: NotaIn, request: Request, db: Database = Depends(obtener_db),
         quien: Quien = Depends(requiere("personas.notas"))):
    previa = _idempotente(db, quien, request)
    if previa is not None:
        return previa
    p = proyeccion.persona_activa(db, pid)
    proyeccion.exigir_tratable(p, quien, "nota")
    _reunion_permitida(db, body.reunion_id, quien)  # la nota «en la reunión» solo en una que se puede ver
    nueva = {"id": str(ObjectId()), "texto": body.texto.strip(), "autor": quien.usuario, "autor_uid": quien.uid,
             "creado_en": bd.ahora(), "reunion_id": body.reunion_id}
    # Ya no toca `ultimo_contacto`: solo los acercamientos efectivos y las reuniones cuentan como contacto
    escribir(db, pid, [{"$set": {"notas": {"$concatArrays": [{"$ifNull": ["$notas", []]}, [_lit(nueva)]]}}},
                       etapa_actualizado(quien)])
    bd.auditar(db, quien, "nota", "persona", pid, {"reunion_id": body.reunion_id}, reunion=body.reunion_id)
    return _guardar_idem(db, quien, request, 201, ficha_respuesta(db, quien, pid), pid)


@r.delete("/personas/{pid}/notas/{nid}")
def borrar_nota(pid: int, nid: str, db: Database = Depends(obtener_db),
                quien: Quien = Depends(requiere("personas.notas"))):
    p = proyeccion.persona_activa(db, pid)
    proyeccion.exigir_tratable(p, quien, "nota")
    n = next((n for n in p.get("notas") or [] if n.get("id") == nid), None)
    if n is None:
        raise HTTPException(404, "La nota no existe")
    if not quien.administra and n.get("autor_uid") != quien.uid:
        raise _prohibido("Solo puede borrar sus propias notas")
    escribir(db, pid, [{"$set": {"notas": {"$filter": {"input": {"$ifNull": ["$notas", []]}, "as": "n",
                                                        "cond": {"$ne": ["$$n.id", nid]}}}}}])
    bd.auditar(db, quien, "borrar_nota", "persona", pid, {"nota": nid})
    return ficha_respuesta(db, quien, pid)


class UbicacionIn(BaseModel):
    lat: float = Field(..., ge=6.3, le=7.5)
    lon: float = Field(..., ge=-74.6, le=-73.6)
    fuente: Literal["gps"] | None = None
    precision_m: int | None = Field(None, ge=0, le=100)


@r.put("/personas/{pid}/ubicacion")
def ubicar(pid: int, body: UbicacionIn, db: Database = Depends(obtener_db),
           quien: Quien = Depends(requiere("personas.ubicar"))):
    antes = proyeccion.persona_activa(db, pid, {"lat": 1, "lon": 1, "punto": 1, "consentimiento": 1,
                                                **proyeccion.CAMPOS_TIPO_VISIBLE})
    proyeccion.exigir_tratable(antes, quien, "ubicar")
    lat, lon = round(body.lat, 6), round(body.lon, 6)
    completados = [] if modelo.tiene_dato(antes, "ubicacion") else ["ubicacion"]
    escribir(db, pid, [{"$set": {"lat": lat, "lon": lon, "punto": _lit(modelo.punto(lat, lon)), "geo_precision": "manual",
                                 "geo_manual": "punto", "geo_fuente": _lit(body.fuente),
                                 "precision_m": _lit(body.precision_m), **reubicada(db, quien, antes)}},
                       etapa_avance(completados, quien), etapa_actualizado(quien)])
    bd.recalcular_completitud(db, [pid])
    bd.auditar(db, quien, "ubicar", "persona", pid,
               {"antes": [antes.get("lat"), antes.get("lon")], "despues": [lat, lon], "fuente": body.fuente},
               campos=["ubicacion"], completados=completados)
    return ficha_respuesta(db, quien, pid)


@r.delete("/personas/{pid}/ubicacion")
def ubicacion_automatica(pid: int, db: Database = Depends(obtener_db),
                         quien: Quien = Depends(requiere("personas.ubicar"))):
    p = proyeccion.persona_activa(db, pid, {"consentimiento": 1, **proyeccion.CAMPOS_TIPO_VISIBLE})
    proyeccion.exigir_tratable(p, quien, "ubicar")
    escribir(db, pid, [{"$set": {"geo_manual": False, "geo_fuente": None, "precision_m": None,
                                 **reubicada(db, quien, p)}}, etapa_actualizado(quien)])
    georreferenciar_y_punto(db, [pid])
    bd.recalcular_completitud(db, [pid])
    bd.auditar(db, quien, "ubicacion_automatica", "persona", pid, None, campos=["ubicacion"])
    return ficha_respuesta(db, quien, pid)


# ───────────────────────────── Fusión y supresión (solo A y K) ─────────────────────────────

class FusionIn(BaseModel):
    con_id: int


@r.post("/personas/{pid}/fusionar")
def fusionar(pid: int, body: FusionIn, db: Database = Depends(obtener_db), quien: Quien = Depends(requiere("admin"))):
    a = db.personas.find_one({"_id": pid, **bd.ACTIVA}, {"cedula": 1})
    b = db.personas.find_one({"_id": body.con_id, **bd.ACTIVA}, {"cedula": 1})
    if a is None or b is None or pid == body.con_id:
        raise HTTPException(404, "Alguna de las dos fichas no existe")
    if a.get("cedula") and b.get("cedula") and a["cedula"] != b["cedula"]:
        raise HTTPException(409, "Las dos fichas tienen cédulas distintas: son personas diferentes")
    bd.fusionar(db, pid, body.con_id, quien, quien.ip)
    db.acercamientos.update_many({"persona_id": body.con_id}, {"$set": {"persona_id": pid}})
    db.autorizaciones.update_many({"persona_id": body.con_id}, {"$set": {"persona_id": pid}})
    from . import acercamientos as ac
    ac.recalcular_abordaje(db, pid)
    return ficha_respuesta(db, quien, pid)


@r.delete("/personas/{pid}")
def suprimir(pid: int, bloquear: bool = True, db: Database = Depends(obtener_db),
             quien: Quien = Depends(requiere("admin"))):
    """Eliminar a un habitante (A y K): borra los datos personales de la ficha y de las unidas con ella, lo ligado
    (acercamientos y autorizaciones anónimos, idempotencia, conversaciones, filas de planillas) y sus datos de la
    auditoría (`bd.suprimir`). Por defecto es la supresión a pedido del titular (Ley 1581): deja una huella cifrada
    para que nadie la vuelva a registrar ni una importación la vuelva a crear. Con `bloquear=0` (un registro errado o
    de prueba) no deja huella y de las planillas solo suelta su fila: se puede volver a registrar o cargar."""
    if not db.personas.find_one({"_id": pid}, {"_id": 1}):
        raise HTTPException(404, "No existe")
    bd.suprimir(db, pid, quien, quien.ip, bloquear=bloquear)
    return {"ok": True}
