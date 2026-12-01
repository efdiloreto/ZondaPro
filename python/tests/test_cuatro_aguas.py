# Copyright (c) 2018-2026, Eduardo Di Loreto <efdiloreto@gmail.com>

# This file is part of Zonda.

# Zonda is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# Zonda is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with Zonda.  If not, see <https://www.gnu.org/licenses/>.

"""Referencias reglamentarias y cobertura geométrica de cuatro aguas."""

import math

import numpy as np
import pytest

from zonda.cirsoc.cp.edificio import CubiertaComponentes
from zonda.cirsoc.geometria.cuatro_aguas import area, faldones, zonas_componentes
from zonda.cirsoc.geometria.cubiertas import Cubierta
from zonda.cirsoc.geometria.edificio import Edificio as GeometriaEdificio
from zonda.enums import TipoCubierta
from zonda.enums import ZonaComponenteCubiertaEdificio as Zona
from zonda.excepciones import ErrorLineamientos
from zonda.graficos import mallas
from zonda.mcp.herramientas import calcular_edificio


def respuesta(angulo=15, ancho=20, longitud=30):
    return calcular_edificio(
        ancho=ancho,
        longitud=longitud,
        elevacion=0,
        altura_alero=6,
        altura_cumbrera=6 + ancho / 2 * math.tan(math.radians(angulo)),
        tipo_cubierta="CUATRO_AGUAS",
        cerramiento="CERRADO",
        velocidad=45,
        categoria_exp="C",
        componentes_cubierta={"panel": 2},
    )


def test_geometria_area_y_volumen_no_son_dos_aguas():
    cubierta = Cubierta(20, 30, 6, 11, TipoCubierta.CUATRO_AGUAS)
    assert cubierta.angulo == pytest.approx(math.degrees(math.atan(0.5)))
    assert cubierta.area == pytest.approx(600 / math.cos(math.atan(0.5)))
    assert cubierta.area_mojinete == 0
    edificio = GeometriaEdificio(20, 30, 0, 6, 11, TipoCubierta.CUATRO_AGUAS)
    assert edificio.areas.frontal == 120
    assert edificio.areas.trasera == 120
    assert edificio.volumen == pytest.approx(3600 + 5 * (300 - 400 / 6))


@pytest.mark.parametrize(
    "angulo,referencia,esperados",
    [
        (15, "Tabla C 5.3-6", (-1.8, -2.4, -2.6)),
        (25, "Tabla C 5.3-7", (-1.4, -2.0, -2.0)),
        (45, "Tabla C 5.3-8", (-1.5, -1.8, -2.4)),
        (36, "Figura 5.3-2G, Nota 6", (-1.45, -1.9, -2.2)),
    ],
)
def test_coeficientes_tablas_y_nota_6(angulo, referencia, esperados):
    cp = CubiertaComponentes(
        20, 30, 8, angulo, TipoCubierta.CUATRO_AGUAS, componentes={"panel": 1}
    )
    assert cp.referencia == referencia
    valores = {fila.zona_componente: fila.valor for fila in cp.entradas}
    for zona, esperado in zip((Zona.UNO, Zona.DOS, Zona.TRES), esperados, strict=True):
        assert valores[zona] == pytest.approx(esperado)
    assert valores[Zona.TODAS] == pytest.approx(0.7)


def test_area_efectiva_se_interpola_logaritmicamente():
    cp = CubiertaComponentes(
        20, 30, 8, 15, TipoCubierta.CUATRO_AGUAS, componentes={"panel": math.sqrt(40)}
    )
    fila = next(f for f in cp.entradas if f.zona_componente == Zona.UNO)
    assert fila.valor == pytest.approx(-1.3)


@pytest.mark.parametrize("ancho,longitud", [(20, 30), (20, 20), (2, 3)])
def test_zonas_particionan_la_planta(ancho, longitud):
    assert sum(area(c) for c in faldones(ancho, longitud)) == pytest.approx(
        ancho * longitud
    )
    zonas = zonas_componentes(ancho, longitud, 1)
    assert sum(area(c) for clips in zonas.values() for c in clips) == pytest.approx(
        ancho * longitud
    )


@pytest.mark.parametrize(
    "angulo", [5, 7, 7.001, 9.999, 10, 15, 20, 20.001, 27, 27.001, 36, 45]
)
@pytest.mark.parametrize("longitud", [20, 30])
def test_mcp_cubre_cubierta_y_casos_sin_solapes(angulo, longitud):
    r = respuesta(angulo, longitud=longitud)
    assert "error_componentes" not in r
    total = 20 * longitud / math.cos(math.radians(angulo))
    componentes = r["zonas"]["componentes"]["cubierta"]
    assert sum(
        mallas.area(c) for clips in componentes.values() for c in clips
    ) == pytest.approx(total)
    for direccion in ("NORMAL", "PARALELO"):
        filas = [
            f
            for f in r["resultados_sprfv"]
            if f["zona"] == "CUBIERTA" and f["direccion"] == direccion
        ]
        grupos = r["zonas"]["sprfv"]["cubierta"][direccion]
        assert len(filas) == len(grupos)
        for caso in ("NEGATIVA", "POSITIVA"):
            poligonos = [
                c
                for f, grupo in zip(filas, grupos.values(), strict=True)
                if (
                    (f.get("caso") or "NEGATIVA") == caso
                    if f.get("posicion") is None
                    else f.get("caso") in (None, caso)
                )
                for c in grupo
            ]
            assert sum(mallas.area(c) for c in poligonos) == pytest.approx(total)
            assert all(np.dot(mallas.normal(c), (0, 1, 0)) > 0 for c in poligonos)
            # La presión neta se comprueba independientemente de su serialización.
        for f in filas:
            if f.get("pos") is not None:
                assert math.isfinite(f["pos"])


@pytest.mark.parametrize("cambio", [{"alero": 1}, {"parapeto": 1}, {"ancho": 40}])
def test_rechaza_geometria_no_implementada(cambio):
    datos = {
        "ancho": 20,
        "longitud": 30,
        "altura_alero": 6,
        "altura_cumbrera": 8,
        "tipo_cubierta": TipoCubierta.CUATRO_AGUAS,
    }
    datos.update(cambio)
    with pytest.raises(ErrorLineamientos):
        Cubierta(**datos)


def edificio_cuatro_aguas(angulo=15):
    from zonda.cirsoc import Edificio
    from zonda.enums import CategoriaExposicion, Cerramiento

    return Edificio(
        20,
        30,
        0,
        6,
        6 + 10 * math.tan(math.radians(angulo)),
        TipoCubierta.CUATRO_AGUAS,
        Cerramiento.CERRADO,
        45,
        True,
        CategoriaExposicion.C,
        False,
        componentes_cubierta={"panel": 2},
    )


@pytest.mark.parametrize("angulo", [5, 15, 36])
def test_escena_asigna_presiones_a_todos_los_faldones(qapp, angulo):
    from zonda.enums import (
        DireccionVientoMetodoDireccionalSprfv,
        TipoPresionCubiertaBarloventoSprfv,
        Unidad,
    )
    from zonda.graficos.escena import Escena3D
    from zonda.graficos.escenas.edificio import PresionesSprfvMetodoDireccional

    escena = Escena3D()
    presiones = PresionesSprfvMetodoDireccional(
        escena, edificio_cuatro_aguas(angulo), Unidad.N
    )
    for direccion in DireccionVientoMetodoDireccionalSprfv:
        presiones.actualizar_direccion_viento(direccion)
        for caso in TipoPresionCubiertaBarloventoSprfv:
            presiones.actualizar_presion_cubierta_inclinada(caso)
            presiones.actualizar_gcpi(1)
            filas = [
                f
                for f in presiones.director.filas_cuatro_aguas
                if f.direccion == direccion
            ]
            for fila, actores in zip(
                filas, presiones.director.obtener_cubierta().values(), strict=True
            ):
                caso_fila = fila.caso
                if fila.posicion is None and caso_fila is None:
                    caso_fila = TipoPresionCubiertaBarloventoSprfv.NEGATIVA
                activo = caso_fila is None or caso_fila == caso
                for actor in actores:
                    assert actor.visible == activo
                    if activo:
                        assert actor.fila is fila
    escena.limpiar()


def test_reporte_pdf_y_proyecto(qapp, tmp_path):
    from zonda import pdf, proyecto
    from zonda.enums import Estructura
    from zonda.widgets.reportes.edificio import documento

    doc = documento(edificio_cuatro_aguas(36))
    destino = tmp_path / "cuatro-aguas.pdf"
    pdf.exportar_pdf(doc, str(destino))
    assert destino.read_bytes().startswith(b"%PDF-")
    archivo = tmp_path / "cuatro-aguas.zda"
    proyecto.guardar(
        archivo, Estructura.EDIFICIO, {"tipo_cubierta": TipoCubierta.CUATRO_AGUAS}
    )
    _, estado = proyecto.abrir(archivo)
    assert estado["tipo_cubierta"] == TipoCubierta.CUATRO_AGUAS


def test_presion_neta_y_bandas_longitudinales_incluyen_extremos():
    r = respuesta(15)
    filas = [
        f
        for f in r["resultados_sprfv"]
        if f["zona"] == "CUBIERTA" and f["direccion"] == "PARALELO"
    ]
    assert all(f.get("posicion") is None for f in filas)
    negativas = [f for f in filas if f.get("caso") is None]
    assert [f["cp"] for f in negativas] == pytest.approx([-0.9, -0.9, -0.5, -0.3])
    for f in filas:
        assert f["pos"] == pytest.approx(
            f["q"]["valor"] * (f["factor_rafaga"] * f["cp"] - f["gcpi"])
        )
        assert f["neg"] == pytest.approx(
            f["q"]["valor"] * (f["factor_rafaga"] * f["cp"] + f["gcpi"])
        )


@pytest.mark.parametrize("altura,angulo", [(21, 36), (8, 46)])
def test_limites_de_componentes_no_se_extrapolan(altura, angulo):
    cp = CubiertaComponentes(
        20, 30, altura, angulo, TipoCubierta.CUATRO_AGUAS, componentes={"panel": 2}
    )
    with pytest.raises(ErrorLineamientos):
        _ = cp.entradas


def test_proyecto_anterior_se_sigue_abriendo(tmp_path):
    import json

    from zonda import proyecto
    from zonda.enums import Estructura

    archivo = tmp_path / "anterior.zda"
    proyecto.guardar(
        archivo, Estructura.EDIFICIO, {"tipo_cubierta": TipoCubierta.DOS_AGUAS}
    )
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    datos["version_formato"] = 5
    archivo.write_text(json.dumps(datos), encoding="utf-8")
    assert proyecto.abrir(archivo)[1]["tipo_cubierta"] == TipoCubierta.DOS_AGUAS


@pytest.mark.parametrize("angulo", [10, 15, 30, 45])
def test_campo_normal_divide_ambos_triangulos(angulo):
    r = respuesta(angulo)
    filas = [
        f
        for f in r["resultados_sprfv"]
        if f["zona"] == "CUBIERTA" and f["direccion"] == "NORMAL"
    ]
    grupos = r["zonas"]["sprfv"]["cubierta"]["NORMAL"]
    assert len(filas) == 3
    for fila, poligonos in zip(filas, grupos.values(), strict=True):
        assert fila.get("rango") is None
        # Un trapecio completo y dos mitades triangulares, sin huecos.
        assert len(poligonos) == 3
        if fila["posicion"] == "BARLOVENTO":
            assert all(p[0] >= 10 - 1e-8 for c in poligonos for p in c)
        else:
            assert all(p[0] <= 10 + 1e-8 for c in poligonos for p in c)
        triangulos = [c for c in poligonos if len(c) == 3]
        assert len(triangulos) == 2
        assert all(mallas.area(c) > 0 for c in triangulos)


@pytest.mark.parametrize(
    "altura,esperados", [(30, [-1.3, -0.7]), (10, [-0.9, -0.9, -0.5, -0.3])]
)
def test_paralelo_no_reduce_area_y_usa_longitud_global(altura, esperados):
    from zonda.cirsoc.cp.edificio import CubiertaSprfvMetodoDireccional
    from zonda.enums import DireccionVientoMetodoDireccionalSprfv as Direccion

    cp = CubiertaSprfvMetodoDireccional(10, 30, altura, 30, TipoCubierta.CUATRO_AGUAS)
    negativas = [
        f for f in cp.entradas if f.direccion == Direccion.PARALELO and f.caso is None
    ]
    assert [f.valor for f in negativas] == pytest.approx(esperados)
    assert all(f.posicion is None for f in negativas)


def test_normal_10_grados_no_reduce_el_coeficiente_menos_uno_tres():
    from zonda.cirsoc.cp.edificio import CubiertaSprfvMetodoDireccional
    from zonda.enums import DireccionVientoMetodoDireccionalSprfv as Direccion
    from zonda.enums import PosicionCubiertaAleroSprfv as Posicion
    from zonda.enums import TipoPresionCubiertaBarloventoSprfv as Caso

    cp = CubiertaSprfvMetodoDireccional(20, 30, 20, 10, TipoCubierta.CUATRO_AGUAS)
    fila = next(
        f
        for f in cp.entradas
        if f.direccion == Direccion.NORMAL
        and f.posicion == Posicion.BARLOVENTO
        and f.caso == Caso.NEGATIVA
    )
    assert fila.valor == pytest.approx(-1.3)


def test_tabla_normal_30_grados_relacion_mitad():
    from zonda.cirsoc.cp.edificio import CubiertaSprfvMetodoDireccional
    from zonda.enums import DireccionVientoMetodoDireccionalSprfv as Direccion
    from zonda.enums import PosicionCubiertaAleroSprfv as Posicion
    from zonda.enums import TipoPresionCubiertaBarloventoSprfv as Caso

    cp = CubiertaSprfvMetodoDireccional(20, 40, 10, 30, TipoCubierta.CUATRO_AGUAS)
    filas = [f for f in cp.entradas if f.direccion == Direccion.NORMAL]
    valores = {(f.posicion, f.caso): f.valor for f in filas}
    assert valores[(Posicion.BARLOVENTO, Caso.NEGATIVA)] == pytest.approx(-0.2)
    assert valores[(Posicion.BARLOVENTO, Caso.POSITIVA)] == pytest.approx(0.2)
    assert valores[(Posicion.SOTAVENTO, None)] == pytest.approx(-0.6)


def test_resultante_normal_conserva_superficie_y_presion_por_caso():
    r = respuesta(30, longitud=40)
    filas = [
        f
        for f in r["resultados_sprfv"]
        if f["zona"] == "CUBIERTA" and f["direccion"] == "NORMAL"
    ]
    grupos = r["zonas"]["sprfv"]["cubierta"]["NORMAL"]
    for caso in ("NEGATIVA", "POSITIVA"):
        for signo in ("pos", "neg"):
            fuerza = np.zeros(3)
            for f, caras in zip(filas, grupos.values(), strict=True):
                if f.get("caso") not in (None, caso):
                    continue
                for cara in caras:
                    fuerza -= f[signo] * mallas.area(cara) * mallas.normal(cara)
            pw = next(f[signo] for f in filas if f.get("caso") == caso)
            ps = next(f[signo] for f in filas if f.get("posicion") == "SOTAVENTO")
            # Integral independiente en planta: 400 m² por semiplanta,
            # 300 m² de proyección horizontal por trapecio longitudinal.
            assert fuerza[1] == pytest.approx(-(pw + ps) * 400)
            assert fuerza[0] == pytest.approx(
                (ps - pw) * math.tan(math.radians(30)) * 300
            )
            assert fuerza[2] == pytest.approx(0, abs=1e-8)


@pytest.mark.parametrize("angulo", [5, 15, 36])
@pytest.mark.parametrize("longitud", [20, 30])
def test_cada_punto_de_planta_pertenece_a_un_solo_poligono(angulo, longitud):
    r = respuesta(angulo, longitud=longitud)

    def contiene(cara, x, t):
        vertices = [(p[0], -p[2]) for p in cara]
        productos = [
            (q[0] - p[0]) * (t - p[1]) - (q[1] - p[1]) * (x - p[0])
            for p, q in zip(vertices, vertices[1:] + vertices[:1])
        ]
        return all(v >= -1e-9 for v in productos)

    for direccion in ("NORMAL", "PARALELO"):
        filas = [
            f
            for f in r["resultados_sprfv"]
            if f["zona"] == "CUBIERTA" and f["direccion"] == direccion
        ]
        grupos = r["zonas"]["sprfv"]["cubierta"][direccion]
        for caso in ("NEGATIVA", "POSITIVA"):
            caras = [
                c
                for f, grupo in zip(filas, grupos.values(), strict=True)
                if (
                    (f.get("caso") or "NEGATIVA") == caso
                    if f.get("posicion") is None
                    else f.get("caso") in (None, caso)
                )
                for c in grupo
            ]
            # Coordenadas interiores no coincidentes con cumbreras, bordes ni bandas.
            for i in range(17):
                for j in range(23):
                    x, t = 20 * (i + 0.371) / 17, longitud * (j + 0.619) / 23
                    assert sum(contiene(c, x, t) for c in caras) == 1
