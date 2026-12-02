"""Las clases de origen de una ficha (`modelo.clase_origen`, `modelo.CLASES_ORIGEN`) y los seis valores de `fuente` que
las filtran (`modelo.filtro_origen`, `api/filtros.py`): «en varias bases», «solo en» cada base importada y «creada en
el sistema». Son una partición (cada ficha activa está en una sola clase y las seis suman el total), la consulta y la
función de Python coinciden ficha por ficha, `ambas` y las fuentes sueltas filtran como antes, y planilleros y
consultores reciben 403 con cada valor. Es el contrato que comparten el mapa (segmento «Base de origen») y los
reportes («De qué bases viene la gente»).

Solo fichas inventadas. La clasificación y la traducción corren sin MongoDB; lo demás, con MongoDB (como en CI)."""
from __future__ import annotations

import itertools

import pytest
from fastapi import HTTPException

from app import acceso, modelo
from app.api import filtros as F
from app.db import ACTIVA
from ayudas_g3 import coordinador
from conftest import CASCO, insertar_personas

CLASES = ("varias", "solo_tramites", "solo_cedulas", "solo_general", "solo_planilla", "sistema")
IMPORTADAS = ("tramites", "cedulas", "general", "planilla")
FUENTES = (*IMPORTADAS, "reunion", "manual")  # todo lo que puede haber en `fuentes` de una ficha
VEDADAS = ("cedulas", "general", "ambas", *CLASES)
LIBRES = ("tramites", "planilla", "reunion", "manual")  # las que un planillero sí puede filtrar


# ───────────────────────────── La clasificación y la consulta (sin base) ─────────────────────────────

def _y(**params) -> list[dict]:
    """Lo que `filtro()` suma a la condición de «ficha activa»."""
    return F.filtro(F.Filtros(**params))["$and"][1:]


def test_el_catalogo_de_clases():
    assert tuple(modelo.CLASES_ORIGEN) == CLASES  # en el orden de las leyendas y los reportes
    assert modelo.CLASES_ORIGEN["varias"] == "En varias bases"
    assert modelo.CLASES_ORIGEN["solo_tramites"] == "Solo en Trámites"
    assert modelo.CLASES_ORIGEN["sistema"] == "Creada en el sistema"
    nombres = list(modelo.CLASES_ORIGEN.values())
    assert all(isinstance(n, str) and n.strip() == n and n for n in nombres) and len(set(nombres)) == len(CLASES)
    assert tuple(modelo.IMPORTADAS) == IMPORTADAS
    # Ninguna clase se llama como una fuente ni como «ambas»: en `fuente` conviven sin pisarse
    assert not set(CLASES) & {*FUENTES, "ambas", "panel", "consultor", "titular", "otra_base"}


@pytest.mark.parametrize("fuentes, clase", [
    # La creó el sistema: la primera fuente no es una base importada (o no hay ninguna), venga lo que venga después
    ([], "sistema"), (None, "sistema"), (["manual"], "sistema"), (["reunion"], "sistema"),
    (["manual", "cedulas"], "sistema"), (["reunion", "tramites", "cedulas", "general", "planilla"], "sistema"),
    # La creó una importación y está en una sola base: las fuentes del sistema que se sumaron después no cuentan
    (["tramites"], "solo_tramites"), (["cedulas"], "solo_cedulas"), (["general"], "solo_general"),
    (["planilla"], "solo_planilla"), (["tramites", "reunion"], "solo_tramites"),
    (["planilla", "manual", "reunion"], "solo_planilla"),
    # En dos o más bases importadas, en cualquier orden y con lo que haya en medio
    (["tramites", "cedulas"], "varias"), (["cedulas", "tramites"], "varias"), (["general", "planilla"], "varias"),
    (["tramites", "manual", "planilla"], "varias"), (["cedulas", "general", "planilla", "tramites"], "varias"),
    # Lectura tolerante: repetidas, fuentes que el panel no conoce, una tupla y lo que no es una lista
    (["general", "general"], "solo_general"), (["cedulas", "otra"], "solo_cedulas"), (["otra", "cedulas"], "sistema"),
    (["otra"], "sistema"), (["tramites", None], "solo_tramites"), ([None, "tramites"], "sistema"),
    (("planilla", "cedulas"), "varias"), ("tramites", "sistema"), ({"tramites": 1}, "sistema"), (7, "sistema"),
])
def test_clase_origen(fuentes, clase):
    assert modelo.clase_origen(fuentes) == clase


def test_clase_origen_es_una_particion_y_no_cambia_lo_que_recibe():
    """Toda lista cae en una clase del catálogo, y solo la deciden la primera fuente y las bases importadas que trae."""
    for n in range(len(FUENTES) + 1):
        for lista in itertools.permutations(FUENTES, n):
            copia = list(lista)
            clase = modelo.clase_origen(copia)
            assert clase in modelo.CLASES_ORIGEN and copia == list(lista)
            bases = {f for f in lista if f in IMPORTADAS}
            if not lista or lista[0] not in IMPORTADAS:
                assert clase == "sistema", lista
            elif len(bases) > 1:
                assert clase == "varias", lista
            else:
                assert clase == f"solo_{lista[0]}", lista


def test_la_consulta_de_cada_clase():
    importada = {"fuentes.0": {"$in": list(IMPORTADAS)}}
    assert _y(fuente="sistema") == [{"fuentes.0": {"$nin": list(IMPORTADAS)}}]
    (varias,) = _y(fuente="varias")
    assert set(varias) == {"fuentes.0", "$or"} and varias["fuentes.0"] == importada["fuentes.0"]
    pares = [frozenset(o["fuentes"]["$all"]) for o in varias["$or"]]
    assert all(set(o) == {"fuentes"} and set(o["fuentes"]) == {"$all"} for o in varias["$or"])
    assert len(pares) == 6 and set(pares) == {frozenset(p) for p in itertools.combinations(IMPORTADAS, 2)}
    for base in IMPORTADAS:
        otras = [b for b in IMPORTADAS if b != base]
        assert _y(fuente=f"solo_{base}") == [{"$and": [importada, {"fuentes": base}, {"fuentes": {"$nin": otras}}]}]
    # Cada valor de `fuente` que es una clase pasa por `modelo.filtro_origen`, que no admite otra cosa
    for clase in CLASES:
        assert _y(fuente=clase) == [modelo.filtro_origen(clase)]
    for otra in ("ambas", "tramites", "solo_", "solo_reunion", "solo_manual", "", "todas"):
        with pytest.raises(ValueError):
            modelo.filtro_origen(otra)
    # Un documento nuevo en cada llamada: cambiar uno no cambia el siguiente
    a = modelo.filtro_origen("varias")
    a["$or"].clear()
    a["fuentes.0"]["$in"].append("manual")
    assert modelo.filtro_origen("varias") == varias and tuple(modelo.IMPORTADAS) == IMPORTADAS


def test_ambas_y_las_fuentes_sueltas_se_traducen_como_antes():
    assert _y(fuente="ambas") == [{"fuentes": {"$all": ["tramites", "cedulas"]}}]
    for fuente in FUENTES:
        assert _y(fuente=fuente) == [{"fuentes": fuente}]
    # Un valor desconocido (o vacío) no filtra, como siempre
    for nada in ("no_existe", "solo_reunion", "otra_base", "panel", "", None):
        assert _y(fuente=nada) == []
    # Con otros filtros va dentro del mismo `$and`
    assert _y(zona="rural", fuente="sistema") == [{"zona": "rural"}, modelo.filtro_origen("sistema")]


def test_los_valores_vedados():
    assert tuple(F.FUENTES_VEDADAS) == VEDADAS
    assert not set(F.FUENTES_VEDADAS) & set(LIBRES)


# ───────────────────────────── Con fichas (MongoDB) ─────────────────────────────

# Listas que una unión de fichas o el código viejo pudieron dejar: repetidas, fuentes sin catalogar y valores vacíos
RARAS = (["tramites", "tramites"], ["cedulas", "otra"], ["otra", "cedulas"], ["otra"], ["general", None],
         [None, "general"])


def _listas() -> list[list]:
    """Todo lo que distingue una clase: cada subconjunto de las seis fuentes, con cada una de las suyas en primer lugar
    (la de creación), la lista vacía y las raras."""
    out: list[list] = [[]]
    for n in range(1, len(FUENTES) + 1):
        for sub in itertools.combinations(FUENTES, n):
            out += [[primera, *(f for f in sub if f != primera)] for primera in sub]
    return out + [list(r) for r in RARAS]


@pytest.fixture
def fichas(sesion):
    """Una ficha activa por cada lista de `_listas()` (una de cada dos rural, una de cada tres ubicada), dos sin lista
    (el campo no existe o es nulo) y dos que no cuentan: una eliminada y una unida a otra. Devuelve los ids de las
    activas."""
    db = sesion.app.state.db
    listas = _listas()
    datos = []
    for i, lista in enumerate([*listas, [], []]):
        d = {"nombre": f"ORIGENIA INVENTADA {'ABCDEFGHIJ'[i // 26 % 10]}{'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[i % 26]}",
             "fuentes": lista, "zona": "rural" if i % 2 else "urbana", "consentimiento": "si"}
        if i % 3 == 0:
            d.update(lat=round(CASCO[1] + 0.00002 * i, 6), lon=round(CASCO[0] + 0.00002 * i, 6),
                     geo_precision="direccion")
        datos.append(d)
    ids = insertar_personas(db, datos)
    db.personas.update_one({"_id": ids[-2]}, {"$unset": {"fuentes": ""}})
    db.personas.update_one({"_id": ids[-1]}, {"$set": {"fuentes": None}})
    borrada, unida = insertar_personas(db, [
        {"nombre": "ORIGENIA INVENTADA BORRADA", "fuentes": ["tramites"]},
        {"nombre": "ORIGENIA INVENTADA UNIDA", "fuentes": ["cedulas", "general"]}])
    db.personas.update_one({"_id": borrada}, {"$set": {"eliminado": True}})
    db.personas.update_one({"_id": unida}, {"$set": {"fusionada_en": ids[0]}})
    assert len(ids) == len(listas) + 2 == 201
    return ids


def _guardadas(db) -> dict[int, object]:
    """`fuentes` de cada ficha activa, tal como quedó en la base."""
    return {p["_id"]: p.get("fuentes") for p in db.personas.find(ACTIVA, {"fuentes": 1})}


def _ids(db, **params) -> set[int]:
    return {p["_id"] for p in db.personas.find(F.filtro(F.Filtros(**params)), {"_id": 1})}


def _lista(c, **params) -> dict:
    r = c.get("/api/personas", params={"por_pagina": 200, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_filtro_y_clase_origen_coinciden_ficha_por_ficha(sesion, fichas):
    db = sesion.app.state.db
    guardadas = _guardadas(db)
    assert set(guardadas) == set(fichas)  # ni la eliminada ni la unida
    por_clase = {clase: _ids(db, fuente=clase) for clase in CLASES}
    for pid, fuentes in guardadas.items():
        clase = modelo.clase_origen(fuentes)
        assert [c for c in CLASES if pid in por_clase[c]] == [clase], (fuentes, clase)
    # Una partición: las seis clases tienen fichas, no se pisan y suman el total
    assert all(por_clase.values())
    assert sum(len(v) for v in por_clase.values()) == len(guardadas) == db.personas.count_documents(F.filtro(F.Filtros()))
    assert set().union(*por_clase.values()) == set(guardadas)


def test_las_seis_clases_suman_el_total_en_habitantes_y_en_el_mapa(sesion, fichas):
    todas = _lista(sesion)["total"]
    assert todas == len(fichas)
    totales = {}
    for clase in CLASES:
        r = _lista(sesion, fuente=clase)
        totales[clase] = r["total"]
        # Cada fila que sale es de esa clase (caben todas en una página)
        assert r["total"] == len(r["filas"]) > 0, clase
        assert {modelo.clase_origen(f["fuentes"]) for f in r["filas"]} == {clase}
    assert sum(totales.values()) == todas
    # También con otro filtro encima
    rurales = _lista(sesion, zona="rural")["total"]
    assert 0 < rurales < todas
    assert sum(_lista(sesion, zona="rural", fuente=clase)["total"] for clase in CLASES) == rurales
    # El mapa usa el mismo filtro: total, ubicadas y puntos se reparten entre las seis sin repetir a nadie
    mapa = sesion.get("/api/mapa/puntos").json()
    partes = []
    for clase in CLASES:
        r = sesion.get("/api/mapa/puntos", params={"fuente": clase})
        assert r.status_code == 200, r.text
        partes.append(r.json())
    assert sum(x["total"] for x in partes) == mapa["total"] == todas
    assert sum(x["ubicadas"] for x in partes) == mapa["ubicadas"] > 0
    puntos = [p[0] for x in partes for p in x["puntos"]]
    assert len(puntos) == len(set(puntos)) and set(puntos) == {p[0] for p in mapa["puntos"]}


def test_ambas_y_las_fuentes_sueltas_filtran_como_antes(sesion, fichas):
    db = sesion.app.state.db
    guardadas = {pid: fs if isinstance(fs, list) else [] for pid, fs in _guardadas(db).items()}
    ambas = {pid for pid, fs in guardadas.items() if "tramites" in fs and "cedulas" in fs}
    assert _ids(db, fuente="ambas") == ambas and ambas
    assert _lista(sesion, fuente="ambas")["total"] == len(ambas)
    for fuente in FUENTES:  # «tiene esa fuente», esté o no en otras
        con = {pid for pid, fs in guardadas.items() if fuente in fs}
        assert _ids(db, fuente=fuente) == con and con, fuente
        assert _lista(sesion, fuente=fuente)["total"] == len(con)
    # «ambas» no es «varias»: la creada a mano que después apareció en las dos bases está en la primera y no en la
    # segunda, y la de la base general y una planilla, al revés
    varias = _ids(db, fuente="varias")
    assert ambas - varias and varias - ambas
    assert all(modelo.clase_origen(guardadas[pid]) == "sistema" for pid in ambas - varias)
    # Un valor que no existe no filtra
    assert _ids(db, fuente="no_existe") == set(guardadas)


def test_vedado_a_planilleros_y_consultores(sesion, como):
    db = sesion.app.state.db
    p, c, k = como("planillero"), como("consultor"), coordinador(sesion.app, db)
    for valor in CLASES:
        r = p.get("/api/personas", params={"fuente": valor})
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "permiso", valor
        assert c.get("/api/personas", params={"fuente": valor}).status_code == 403, valor
        # Tampoco entran al mapa, que es donde se segmenta por la base de origen
        for cliente in (p, c):
            assert cliente.get("/api/mapa/puntos", params={"fuente": valor}).status_code == 403, valor
        # El administrador y el coordinador, sí
        for cliente in (sesion, k):
            assert cliente.get("/api/personas", params={"fuente": valor}).status_code == 200, valor
    # Las fuentes que no revelan una base política siguen abiertas al planillero
    for valor in LIBRES:
        assert p.get("/api/personas", params={"fuente": valor}).status_code == 200, valor
    k.close()


@pytest.mark.parametrize("rol", ["planillero", "consultor"])
def test_exigir_permitidos_rechaza_cada_valor(sesion, cfg, rol):
    """La regla en sí, sin depender de qué rutas abre cada rol: 403 `permiso` con las bases políticas, «ambas» y las
    seis clases; nada con las demás fuentes ni sin filtro."""
    db = sesion.app.state.db
    quien = acceso.Quien(uid=77, usuario=f"{rol}.inventado", rol=rol, permisos=acceso.PERMISOS[rol],
                         asignacion={"lugares": [], "areas": []})
    for valor in VEDADAS:
        with pytest.raises(HTTPException) as e:
            F.exigir_permitidos(db, quien, F.Filtros(fuente=valor))
        assert e.value.status_code == 403 and e.value.detail["codigo"] == "permiso", valor
        with pytest.raises(HTTPException) as e:
            F.consulta(db, quien, F.Filtros(fuente=valor))
        assert e.value.status_code == 403, valor
    for valor in (*LIBRES, None, "", "no_existe"):
        F.exigir_permitidos(db, quien, F.Filtros(fuente=valor))
    # A y K pasan con todos
    for jefe in (acceso.quien_admin(cfg),
                 acceso.Quien(uid=78, usuario="coordinador.inventado", rol="coordinador",
                              permisos=acceso.PERMISOS["coordinador"])):
        for valor in VEDADAS:
            F.exigir_permitidos(db, jefe, F.Filtros(fuente=valor))
