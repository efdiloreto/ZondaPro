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

"""Polígonos de una cubierta a cuatro aguas rectangular de pendiente uniforme.

La planta usa (x, t), con t positivo hacia el fondo; la vista usa (x, y, -t).
El ancho no supera a la longitud. Los faldones se ordenan frente, derecha,
fondo e izquierda; su primera arista es siempre el alero.
"""

import math
from collections import defaultdict
from collections.abc import Callable

from zonda.enums import ZonaComponenteCubiertaEdificio as Zona

Punto = tuple[float, float]
PoligonoPlanta = list[Punto]


def faldones(ancho: float, longitud: float) -> tuple[PoligonoPlanta, ...]:
    """Los cuatro faldones, antihorarios en planta, sin vértices repetidos."""
    m = ancho / 2
    caras = (
        [(0, 0), (ancho, 0), (m, m)],
        [(ancho, 0), (ancho, longitud), (m, longitud - m), (m, m)],
        [(ancho, longitud), (0, longitud), (m, longitud - m)],
        [(0, longitud), (0, 0), (m, m), (m, longitud - m)],
    )
    return tuple(list(dict.fromkeys(cara)) for cara in caras)


def recortar(
    poligono: PoligonoPlanta, distancia: Callable[[Punto], float]
) -> PoligonoPlanta:
    """Conserva el semiplano distancia ≥ 0, con intersecciones interpoladas."""
    salida = []
    for p, q in zip(poligono, poligono[1:] + poligono[:1]):
        dp, dq = distancia(p), distancia(q)
        if dp >= -1e-9:
            salida.append(p)
        if (dp < -1e-9) != (dq < -1e-9):
            f = dp / (dp - dq)
            salida.append((p[0] + f * (q[0] - p[0]), p[1] + f * (q[1] - p[1])))
    salida = list(dict.fromkeys(salida))
    return salida if area(salida) > 1e-9 else []


def area(poligono: PoligonoPlanta) -> float:
    """Área horizontal; permite descartar recortes vacíos o degenerados."""
    return (
        abs(
            sum(
                p[0] * q[1] - q[0] * p[1]
                for p, q in zip(poligono, poligono[1:] + poligono[:1])
            )
        )
        / 2
    )


def elevar(
    poligono: PoligonoPlanta,
    ancho: float,
    longitud: float,
    alero: float,
    cumbrera: float,
) -> list[tuple[float, float, float]]:
    """Lleva un polígono recortado al plano de su faldón, normal hacia afuera."""
    pendiente = 2 * (cumbrera - alero) / ancho
    return [
        (x, alero + pendiente * min(x, ancho - x, t, longitud - t), -t)
        for x, t in poligono
    ]


def franja(
    poligono: PoligonoPlanta, eje: int, inicio: float, fin: float
) -> PoligonoPlanta:
    """Intersección con una banda horizontal medida sobre uno de los ejes."""
    return recortar(
        recortar(poligono, lambda p: p[eje] - inicio), lambda p: fin - p[eje]
    )


def zonas_componentes(ancho: float, longitud: float, distancia_a: float) -> dict:
    """Figuras 5.3-2E/F/G: 3 en aleros, 2 en cumbrera/limatesas y 1 interior.

    Todas las distancias son horizontales. Se retiran sucesivamente las
    bandas de borde: los polígonos resultantes no se solapan.
    """
    zonas = defaultdict(list)
    for cara in faldones(ancho, longitud):
        resto = cara
        for i, (p, q) in enumerate(zip(cara, cara[1:] + cara[:1])):
            dx, dt = q[0] - p[0], q[1] - p[1]
            largo = math.hypot(dx, dt)

            def distancia(r, p=p, dx=dx, dt=dt, largo=largo):
                return (dx * (r[1] - p[1]) - dt * (r[0] - p[0])) / largo - distancia_a

            banda = recortar(resto, lambda r: -distancia(r))
            if banda:
                zonas[Zona.TRES if i == 0 else Zona.DOS].append(banda)
            resto = recortar(resto, distancia)
        if resto:
            zonas[Zona.UNO].append(resto)
    return zonas
