"""Registradas y modificadas: el resumen de lo que el equipo le hizo a las fichas (`GET /api/personas/actividad`).

Lo usan la barra «Registradas y modificadas» de Habitantes y la tarjeta «Actividad del equipo» del Panel (A y K), para
no tener que ir a Usuarios a ver cuántas fichas se registraron o cambiaron y, sobre todo, cuáles. Cada cifra es la
cantidad de personas que la lista de Habitantes muestra con el mismo filtro (`cambio_tipo`, `cambio_desde`,
`cambio_hasta` y `cambio_por` de `api/filtros.py`): se cuenta con esa misma consulta, así que el número y la lista que
abre no pueden diferir.

* `periodos`: hoy, ayer, los últimos 7 días y los últimos 30 (días de Colombia, incluidos).
* `serie`: los últimos `DIAS_SERIE` días, uno por uno, para la gráfica del Panel.
* `detalle`: el periodo pedido (por defecto, hoy), con `usuarios`: quién registró y quién modificó, de más a menos. Lo
  cargado de una planilla es de quien la capturó, como en los indicadores de Usuarios.

Cada periodo, el detalle y cada persona del equipo traen además (`cuentas`):

* `las_dos`: el **total** del periodo, las personas registradas o modificadas, cada una una vez. Es el total de la
  lista con `cambio_tipo` vacío (el botón «Todas», el de defecto) y las filas del Excel de Habitantes con ese periodo,
  que trae a todas (también a quien marcó «No autorizó»).
* `en_ambas`: las que están en «Registradas» y en «Modificadas» (la ficha registrada en el periodo y modificada después
  de `filtros.MARGEN_ALTA`): `registradas + modificadas − las_dos`.

Una persona modificada dos días cuenta en los dos: la serie no suma al total del periodo.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone

from pymongo.database import Database

from . import modelo
from .api import filtros as F

DIAS_SERIE = 14
# (clave, días hacia atrás del primer día, días hacia atrás del último)
PERIODOS = (("hoy", 0, 0), ("ayer", 1, 1), ("7d", 6, 0), ("30d", 29, 0))
MAX_DIAS = 366


# Cada cifra de un periodo y el `cambio_tipo` de la lista que la da (None: «Las dos»)
TIPOS = (("registradas", "creado"), ("modificadas", "actualizado"), ("las_dos", None))


def contar(db: Database, tipo: str | None, desde: str | None, hasta: str | None, por: int | None = None) -> int:
    """Cuántas personas lista Habitantes con ese filtro de cambio (y los de defecto: las vigentes). `tipo` None: las
    registradas o modificadas («Las dos»), cada persona una vez."""
    f = F.preparar(db, F.Filtros(cambio_tipo=tipo, cambio_desde=desde, cambio_hasta=hasta, cambio_por=por))
    return db.personas.count_documents(F.filtro(f))


def cuentas(db: Database, desde: str | None, hasta: str | None, por: int | None = None) -> dict:
    """Las cifras de un periodo (y, con `por`, de una persona del equipo): `registradas`, `modificadas`, `las_dos`
    (personas distintas) y `en_ambas` (ver el docstring del módulo). Las tres primeras son `contar` con cada tipo, pero
    preparando el filtro una sola vez: las fichas con un cambio auditado (`filtros.modificadas`) no dependen del tipo,
    así que «Las dos» cuesta una consulta más, no otra pasada por la auditoría."""
    f = F.preparar(db, F.Filtros(cambio_desde=desde, cambio_hasta=hasta, cambio_por=por))
    n: dict[str, int] = {}
    for clave, tipo in TIPOS:
        f.cambio_tipo = tipo
        n[clave] = db.personas.count_documents(F.filtro(f))
    # La unión es exacta (la misma condición con «o»); el tope en 0 es por si la base cambia entre una cuenta y otra
    n["en_ambas"] = max(0, n["registradas"] + n["modificadas"] - n["las_dos"])
    return n


def _inicio(d: date) -> str:
    """El comienzo del día `d` de Colombia, en UTC ISO (como se guardan `creado_en` y `ts`)."""
    return datetime.combine(d, datetime.min.time(), modelo.ZONA).astimezone(timezone.utc).isoformat()


def serie(db: Database, hoy: date, dias: int = DIAS_SERIE) -> list[dict]:
    """Registradas y modificadas de cada uno de los últimos `dias` días. Con las mismas reglas que el filtro de
    Habitantes para un solo día (`filtros.filtro_cambio` y `filtros.modificadas`), pero en pocas consultas: se traen los
    instantes del tramo y se reparten por día aquí, comparando los textos ISO con los mismos límites."""
    primero = hoy - timedelta(days=dias - 1)
    cortes = [_inicio(primero + timedelta(days=i)) for i in range(dias + 1)]  # el comienzo de cada día y el fin
    ini, fin = cortes[0], cortes[-1]
    base = F.filtro(F.preparar(db, F.Filtros()))  # activas y vigentes: lo que la lista muestra sin más filtros

    def dia_de(ts: str) -> int | None:
        i = bisect_right(cortes, ts) - 1
        return i if 0 <= i < dias else None

    registradas = [0] * dias
    for p in db.personas.find({"$and": [base, {"creado_en": {"$gte": ini, "$lt": fin}}]}, {"creado_en": 1}):
        i = dia_de(p["creado_en"])
        if i is not None:
            registradas[i] += 1

    # Modificadas: el último cambio auditado de cada ficha en cada día…
    ultimo: dict[tuple[int, int], str] = {}
    for a in db.auditoria.find({"entidad": "persona", "ts": {"$gte": ini, "$lt": fin},
                                "accion": {"$nin": [*F.LECTURAS_AUDITADAS, "crear"]}}, {"entidad_id": 1, "ts": 1}):
        pid, ts = a.get("entidad_id"), a.get("ts")
        i = dia_de(ts) if isinstance(ts, str) else None
        if isinstance(pid, int) and i is not None and ts > ultimo.get((pid, i), ""):
            ultimo[(pid, i)] = ts
    por_dia: list[set[int]] = [set() for _ in range(dias)]
    if ultimo:
        from .db import _raices_activas
        ids = sorted({pid for pid, _ in ultimo})
        altas = {p["_id"]: F._instante(p.get("creado_en")) for p in db.personas.find({"_id": {"$in": ids}},
                                                                                 {"creado_en": 1})}
        raices = {i: r for i, (r, _) in _raices_activas(db, ids).items()}
        for (pid, i), ts in ultimo.items():
            if pid not in altas:
                continue
            alta, cambio = altas[pid], F._instante(ts)
            if alta is None or cambio is None or cambio - alta > F.MARGEN_ALTA:
                por_dia[i].add(pid)
                if pid in raices:
                    por_dia[i].add(raices[pid])
    # … y lo que cambió sin entrada propia (una importación): `actualizado_en` ese día, creada antes de ese día
    for p in db.personas.find({"actualizado_en": {"$gte": ini, "$lt": fin}}, {"creado_en": 1, "actualizado_en": 1}):
        i = dia_de(p["actualizado_en"])
        if i is not None and (p.get("creado_en") is None or p["creado_en"] < cortes[i]):
            por_dia[i].add(p["_id"])
    todas = sorted(set().union(*por_dia))
    validas = {p["_id"] for p in db.personas.find({"$and": [base, {"_id": {"$in": todas}}]}, {"_id": 1})} if todas else set()
    return [{"dia": (primero + timedelta(days=i)).isoformat(), "registradas": registradas[i],
             "modificadas": len(por_dia[i] & validas)} for i in range(dias)]


def _autores(db: Database, ini: str, fin: str) -> list[int]:
    """Quiénes pudieron registrar o modificar una ficha en el tramo: los que tienen una entrada sobre una persona en la
    auditoría (o capturaron una planilla) y los que figuran como autor en una ficha creada o actualizada entonces."""
    rango = {"$gte": ini, "$lt": fin}
    uids: set = set()
    cond = {"entidad": "persona", "ts": rango, "accion": {"$nin": list(F.LECTURAS_AUDITADAS)}}
    uids.update(db.auditoria.distinct("uid", cond))
    uids.update(db.auditoria.distinct("capturado_por", cond))
    uids.update(db.personas.distinct("creado_por.uid", {"creado_en": rango}))
    uids.update(db.personas.distinct("creado_por.capturado_por", {"creado_en": rango}))
    uids.update(db.personas.distinct("actualizado_por.uid", {"actualizado_en": rango}))
    return sorted(u for u in uids if isinstance(u, int) and not isinstance(u, bool))


def por_usuario(db: Database, desde: str, hasta: str, admin: str | None = None) -> list[dict]:
    """Registradas y modificadas por cada persona del equipo entre `desde` y `hasta` (con sus personas distintas,
    `las_dos`, y las que están en las dos listas, `en_ambas`), de más a menos. `admin`: el nombre de usuario del
    administrador (su uid es 0 y no está en `usuarios`)."""
    ini, fin = F.rango_cambio(desde, hasta)
    uids = _autores(db, ini, fin)
    conocidos = {u["_id"]: u for u in db.usuarios.find({"_id": {"$in": uids}}, {"usuario": 1, "nombre": 1, "rol": 1})}
    out = []
    for uid in uids:
        n = cuentas(db, desde, hasta, uid)
        if not n["registradas"] and not n["modificadas"]:
            continue
        u = conocidos.get(uid) or {}
        es_admin = uid == 0
        out.append({"uid": uid, "usuario": u.get("usuario") or (admin if es_admin else None) or f"usuario {uid}",
                    "nombre": u.get("nombre") or ("Administrador" if es_admin else None),
                    "rol": u.get("rol") or ("admin" if es_admin else None), "registradas": n["registradas"],
                    "modificadas": n["modificadas"], "las_dos": n["las_dos"], "en_ambas": n["en_ambas"]})
    out.sort(key=lambda x: (-(x["registradas"] + x["modificadas"]), x["usuario"]))
    return out


def resumen(db: Database, desde: str | None = None, hasta: str | None = None, admin: str | None = None,
            hoy: date | None = None) -> dict:
    """El cuerpo de `GET /api/personas/actividad` (ver el docstring del módulo). 422 si el periodo está mal escrito, al
    revés o pasa de `MAX_DIAS` días."""
    from fastapi import HTTPException
    hoy = hoy or modelo.hoy_local()
    d, h = F._dia(desde, "Desde") or hoy, F._dia(hasta, "Hasta") or hoy
    if desde and not hasta:
        h = max(d, hoy)
    if hasta and not desde:
        d = h
    if d > h:
        raise HTTPException(422, "La fecha «desde» va después de la fecha «hasta»")
    if (h - d).days >= MAX_DIAS:
        raise HTTPException(422, f"El periodo no puede pasar de {MAX_DIAS} días")
    periodos = []
    for clave, atras_desde, atras_hasta in PERIODOS:
        pd, ph = (hoy - timedelta(days=atras_desde)).isoformat(), (hoy - timedelta(days=atras_hasta)).isoformat()
        n = cuentas(db, pd, ph)
        periodos.append({"clave": clave, "desde": pd, "hasta": ph, "registradas": n["registradas"],
                         "modificadas": n["modificadas"], "las_dos": n["las_dos"], "en_ambas": n["en_ambas"]})
    ds, hs = d.isoformat(), h.isoformat()
    # El periodo pedido, si es uno de los rápidos, ya está contado
    n = next((p for p in periodos if p["desde"] == ds and p["hasta"] == hs), None) or cuentas(db, ds, hs)
    return {
        "hoy": hoy.isoformat(), "periodos": periodos, "serie": serie(db, hoy),
        "detalle": {"desde": ds, "hasta": hs, "registradas": n["registradas"], "modificadas": n["modificadas"],
                    "las_dos": n["las_dos"], "en_ambas": n["en_ambas"], "usuarios": por_usuario(db, ds, hs, admin)},
    }
