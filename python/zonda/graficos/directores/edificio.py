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

"""Contiene clases que selecionan los actores para cada tipo de representación de un edificio (Geometria, Zonas de presiones, etc).
Además proveé métodos para la configuración de la cámara en diferentes posiciones.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from zonda.cirsoc.geometria import cuatro_aguas
from zonda.enums import (
    DireccionVientoMetodoDireccionalSprfv,
    ParedEdificioSprfv,
    PosicionCamara,
    PosicionCubiertaAleroSprfv,
    TipoCubierta,
    ZonaComponenteCubiertaEdificio,
    ZonaComponenteParedEdificio,
    ZonaEdificio,
    ZonaParapeto,
)
from zonda.excepciones import ErrorLineamientos
from zonda.graficos.actores import (
    ActorPresion,
    Poligono,
    actores_poligonos,
    crear_poligono,
    recortar_poligono,
)
from zonda.graficos.directores.utils_geometria import (
    coords_pared_rectangular,
    coords_zona_cubierta,
    coords_zona_cubierta_desde_proyeccion,
    proyeccion_punto_horizontal_sobre_cubierta,
    punto_sobre_vector,
)
from zonda.graficos.directores.utils_iter import aplicar_func_recursivamente

if TYPE_CHECKING:
    from zonda.cirsoc import Edificio
    from zonda.graficos.colores import TablaColores
    from zonda.graficos.escena import Camara, Escena3D

# Ancho mínimo de un rectángulo de zona, para descartar los degenerados.
TOLERANCIA = 1e-9


def _rango(
    opuesto: bool, inicio: float, fin: float, total: float
) -> tuple[float, float]:
    """Un rango de distancias al borde, espejado si se mide desde el opuesto.

    Args:
        opuesto: Indica si las distancias se miden desde el borde opuesto.
        inicio: La distancia al borde donde empieza el rango.
        fin: La distancia al borde donde termina el rango.
        total: La dimensión total sobre la que se espeja.

    Returns:
        El rango, en coordenadas que crecen desde el origen.
    """
    return (total - fin, total - inicio) if opuesto else (inicio, fin)


def _rectangulos_tabla_c_5_3_2(
    ancho_total: float,
    profundidad: float,
    zona_3: float,
    zona_2: float,
    zona_1: float,
) -> dict[
    ZonaComponenteCubiertaEdificio,
    list[tuple[tuple[float, float], tuple[float, float]]],
]:
    """Los rectángulos en planta de las zonas de la Figura 5.3-2A.

    La Zona 3 es una "L" en cada esquina: un brazo de 0,2h de espesor y 0,6h
    de largo sobre cada borde. Lo que queda de la esquina, hasta completar la
    franja de 0,6h, sigue siendo Zona 2.

    Args:
        ancho_total: El ancho de la cubierta en planta, desde el borde exterior
            del voladizo.
        profundidad: La longitud de la cubierta en planta.
        zona_3: El espesor de la "L" de la Zona 3 (0,2h).
        zona_2: El ancho de la franja perimetral compartida.
        zona_1: La distancia al borde donde termina la Zona 1.

    Returns:
        Los rectángulos en planta de cada zona.
    """
    zona_3_rectangulos = []
    zona_2_esquinas = []
    for x_opuesto in (False, True):
        for z_opuesto in (False, True):
            zona_3_rectangulos += [
                (
                    _rango(x_opuesto, 0, zona_2, ancho_total),
                    _rango(z_opuesto, 0, zona_3, profundidad),
                ),
                (
                    _rango(x_opuesto, 0, zona_3, ancho_total),
                    _rango(z_opuesto, zona_3, zona_2, profundidad),
                ),
            ]
            zona_2_esquinas.append(
                (
                    _rango(x_opuesto, zona_3, zona_2, ancho_total),
                    _rango(z_opuesto, zona_3, zona_2, profundidad),
                )
            )

    return {
        ZonaComponenteCubiertaEdificio.TRES: zona_3_rectangulos,
        ZonaComponenteCubiertaEdificio.DOS: [
            # La franja perimetral de 0.6h, sin las "L" de las esquinas.
            ((zona_2, ancho_total - zona_2), (0, zona_2)),
            ((zona_2, ancho_total - zona_2), (profundidad - zona_2, profundidad)),
            ((0, zona_2), (zona_2, profundidad - zona_2)),
            ((ancho_total - zona_2, ancho_total), (zona_2, profundidad - zona_2)),
            *zona_2_esquinas,
        ],
        ZonaComponenteCubiertaEdificio.UNO: [
            ((zona_2, zona_1), (zona_2, profundidad - zona_2)),
            (
                (ancho_total - zona_1, ancho_total - zona_2),
                (zona_2, profundidad - zona_2),
            ),
            ((zona_1, ancho_total - zona_1), (zona_2, zona_1)),
            (
                (zona_1, ancho_total - zona_1),
                (profundidad - zona_1, profundidad - zona_2),
            ),
        ],
        ZonaComponenteCubiertaEdificio.UNO_PRIMA: [
            ((zona_1, ancho_total - zona_1), (zona_1, profundidad - zona_1)),
        ],
    }


class Geometria:
    """Geometria.

    Representa la geometria de un edificio. Inicializa los actores y setea las diferentes posiciones de la camara.
    """

    def __init__(
        self,
        escena: Escena3D,
        ancho: float,
        longitud: float,
        altura_alero: float,
        altura_cumbrera: float,
        tipo_cubierta: TipoCubierta,
        alero: float = 0,
        elevacion: float = 0,
        parapeto: float = 0,
    ) -> None:
        """

        Args:
            escena: La escena que junta los actores.
            ancho: El ancho del edificio.
            longitud: La longitud del edificio.
            altura_alero: La altura de alero del edificio.
            altura_cumbrera: La altura de cumbrera del edificio.
            tipo_cubierta: El tipo de cubierta.
            alero: La dimensión del alero.
            elevacion: La elevación sobre el suelo.
            parapeto: La dimensión del parapeto.
        """
        self.actores_paredes = None
        self.actores_cubierta = None
        self.actores_alero = None
        self.actores_parapeto: dict | None = None

        self.escena = escena
        self.ancho = ancho
        # Se pasa a negativo para que la estructura crezca hacia atras.
        self.longitud = -longitud
        self.altura_alero = altura_alero
        self.altura_cumbrera = altura_cumbrera
        self.tipo_cubierta = tipo_cubierta
        self.alero_ = alero
        self.parapeto_ = parapeto
        self.elevacion = elevacion

    @actores_poligonos(crear_atributo=True, color="BlanchedAlmond", mostrar=True)
    def paredes(self):
        """Genera los actores de las paredes.

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Returns:
            Las coordenadas para cada pared.
        """
        barlovento = self._pared_frente(0, invertir_sentido=True)
        sotavento = self._pared_frente(self.longitud)
        lateral_izq = self._pared_lateral(0, self.altura_alero)
        if self.tipo_cubierta != TipoCubierta.UN_AGUA:
            altura_der = self.altura_alero
        else:
            altura_der = self.altura_cumbrera
        lateral_der = self._pared_lateral(self.ancho, altura_der, invertir_sentido=True)
        return {
            ParedEdificioSprfv.BARLOVENTO: barlovento,
            ParedEdificioSprfv.SOTAVENTO: sotavento,
            ParedEdificioSprfv.LATERAL: (lateral_izq, lateral_der),
        }

    @actores_poligonos(color="LightCoral", mostrar=True)
    def cubierta(self, z_inicio: float, z_fin: float):
        """Genera los actores para la cubierta.

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Args:
            z_inicio: El inicio de la cubierta sobre el eje Z.
            z_fin: El fin de la cubierta sobre el eje Z.

        Returns:
            Las coordenadas para cada zona de la cubierta.
        """
        if self.tipo_cubierta == TipoCubierta.CUATRO_AGUAS:
            return tuple(
                cuatro_aguas.elevar(
                    cara,
                    self.ancho,
                    -self.longitud,
                    self.altura_alero,
                    self.altura_cumbrera,
                )
                for cara in cuatro_aguas.faldones(self.ancho, -self.longitud)
            )
        if self.tipo_cubierta == TipoCubierta.PLANA:
            return self._cubierta_plana(z_inicio, z_fin)
        if self.tipo_cubierta == TipoCubierta.DOS_AGUAS:
            return self._cubierta_dos_aguas(z_inicio, z_fin)
        return self._cubierta_un_agua(z_inicio, z_fin)

    @actores_poligonos(color="LightCoral", mostrar=True)
    def alero(self, z_inicio: float, z_fin: float):
        """Genera los actores para el o los aleros.

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Args:
            z_inicio: El inicio del alero sobre el eje Z.
            z_fin: El fin del alero sobre el eje Z.

        Returns:
            Las coordenadas el o los aleros.
        """
        dist_alero = -self.alero_
        altura_cumbrera = self.altura_cumbrera
        ancho_cumbrera = self.ancho / 2
        if self.tipo_cubierta == TipoCubierta.PLANA:
            altura_cumbrera = self.altura_alero
        elif self.tipo_cubierta == TipoCubierta.UN_AGUA:
            ancho_cumbrera = self.ancho
        alero_izq = coords_zona_cubierta(
            (0, self.altura_alero),
            (ancho_cumbrera, altura_cumbrera),
            z_inicio,
            z_fin,
            dist_inicio=dist_alero,
            dist_fin=0,
            dist_eucl=False,
        )
        if self.tipo_cubierta == TipoCubierta.UN_AGUA:
            return alero_izq
        else:
            alero_der = coords_zona_cubierta(
                (self.ancho, self.altura_alero),
                (self.ancho / 2, altura_cumbrera),
                z_inicio,
                z_fin,
                dist_inicio=dist_alero,
                dist_fin=0,
                dist_eucl=False,
                invertir_sentido=True,
            )
        return {
            PosicionCubiertaAleroSprfv.BARLOVENTO: alero_der,
            PosicionCubiertaAleroSprfv.SOTAVENTO: alero_izq,
        }

    @actores_poligonos(mostrar=True)
    def base(self):
        """Genera el actor para la base del edificio. (Es un poligono que sirve de tapa inferior)

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Returns:
            Las coordenadas de la base.
        """
        return (
            (0, self.elevacion, 0),
            (self.ancho, self.elevacion, 0),
            (self.ancho, self.elevacion, self.longitud),
            (0, self.elevacion, self.longitud),
        )

    @actores_poligonos(crear_atributo=True, mostrar=True)
    def parapeto(self):
        """Genera los actores del parapeto sobre las cuatro paredes.

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Returns:
            Las coordenadas de la banda de cada pared.
        """
        return self._coords_parapeto()

    def _coords_parapeto(self):
        """Determina las coordenadas de las bandas del parapeto.

        Son franjas verticales sobre el borde superior de cada pared, con el
        mismo sentido de recorrido que la pared a la que pertenecen, para que
        la normal de la banda quede del mismo lado que la de la pared.

        Returns:
            Las coordenadas de la banda de cada pared.
        """
        alero = self.altura_alero
        coronacion = alero + self.parapeto_
        ancho, longitud = self.ancho, self.longitud

        def banda(puntos, invertir_sentido):
            if invertir_sentido:
                return puntos[::-1]
            return puntos

        return {
            ParedEdificioSprfv.BARLOVENTO: banda(
                [
                    (0, alero, 0),
                    (0, coronacion, 0),
                    (ancho, coronacion, 0),
                    (ancho, alero, 0),
                ],
                True,
            ),
            ParedEdificioSprfv.SOTAVENTO: banda(
                [
                    (0, alero, longitud),
                    (0, coronacion, longitud),
                    (ancho, coronacion, longitud),
                    (ancho, alero, longitud),
                ],
                False,
            ),
            ParedEdificioSprfv.LATERAL: (
                banda(
                    [
                        (0, alero, 0),
                        (0, coronacion, 0),
                        (0, coronacion, longitud),
                        (0, alero, longitud),
                    ],
                    False,
                ),
                banda(
                    [
                        (ancho, alero, 0),
                        (ancho, coronacion, 0),
                        (ancho, coronacion, longitud),
                        (ancho, alero, longitud),
                    ],
                    True,
                ),
            ),
        }

    def _banda_parapeto(
        self, x0: float, x1: float, z0: float, invertir_sentido: bool = False
    ):
        """Las coordenadas de un tramo de la banda del parapeto.

        El tramo corre sobre una pared frontal o trasera, variando el eje X
        entre x0 y x1 a la profundidad z0, con el sentido de recorrido de la
        pared a la que pertenece.

        Args:
            x0: El inicio del tramo sobre el eje X.
            x1: El fin del tramo sobre el eje X.
            z0: La profundidad sobre el eje Z en la que se encuentra.
            invertir_sentido: Indica si los puntos se tienen que retornar en
                el sentido inverso.

        Returns:
            Las coordenadas del tramo de banda.
        """
        alero = self.altura_alero
        coronacion = alero + self.parapeto_
        coords = [
            (x0, alero, z0),
            (x0, coronacion, z0),
            (x1, coronacion, z0),
            (x1, alero, z0),
        ]
        if invertir_sentido:
            coords.reverse()
        return coords

    def volumen(self) -> float:
        """Calcula el volumen del edificio en m3.

        Returns:
            El volumen del edificio.
        """
        if self.tipo_cubierta == TipoCubierta.CUATRO_AGUAS:
            return self.ancho * abs(self.longitud) * self.altura_alero + (
                self.altura_cumbrera - self.altura_alero
            ) * (self.ancho * abs(self.longitud) / 2 - self.ancho**2 / 6)
        pared = self.actores_paredes[ParedEdificioSprfv.BARLOVENTO]
        return pared.poligono.area() * abs(self.longitud)

    def inicializar_actores(self) -> None:
        """Elimina los actores existentes y genera y añade los actores generados por cada función."""
        self.escena.limpiar()
        self.paredes()
        self.cubierta(0, self.longitud)
        self.base()
        if self.alero_:
            self.alero(0, self.longitud)
        if self.parapeto_ and self.tipo_cubierta == TipoCubierta.PLANA:
            self.parapeto()

    def setear_posicion_camara(self, camara: Camara, posicion: PosicionCamara) -> None:
        """Setea la posición de la camara.

        Args:
            camara: La camara a la que se le setea la vista.
            posicion: La posición a setear.
        """
        camara.setear_punto_focal(self.ancho / 2, 0, self.longitud / 2)
        posiciones = {
            PosicionCamara.SUPERIOR: (
                self.ancho / 2,
                self.altura_alero,
                self.longitud / 2,
            ),
            PosicionCamara.PERSPECTIVA: (self.ancho, self.altura_alero, 0),
            PosicionCamara.IZQUIERDA: (0, 0, self.longitud / 2),
            PosicionCamara.DERECHA: (self.ancho, 0, self.longitud / 2),
            PosicionCamara.FRENTE: (self.ancho / 2, 0, 0),
            PosicionCamara.CONTRAFRENTE: (self.ancho / 2, 0, self.longitud),
        }
        camara.setear_posicion(*posiciones[posicion])

        vector_altura = (1, 0, 0) if posicion == PosicionCamara.SUPERIOR else (0, 1, 0)
        camara.setear_vector_altura(*vector_altura)
        self.escena.encuadrar()

    def _pared_lateral(self, x0: float, altura: float, invertir_sentido: bool = False):
        """Determina las coordenadas de una pared lateral.

        Args:
            x0: La profundidad sobre el eje X en la que se encuentra.
            altura: La altura de la pared
            invertir_sentido: Indica si los puntos se tiene que retornar en el sentido inverso. Es util para cuando se
            quiere que la normal al poligono apareza de un lado o del otro.

        Returns:
            Las coordenadas de una pared lateral.
        """
        return coords_pared_rectangular(
            self.longitud,
            altura,
            altura,
            z0=x0,
            elevacion=self.elevacion,
            sobre_eje_z=True,
            invertir_sentido=invertir_sentido,
        )

    def _pared_frente(self, z0: float, invertir_sentido: bool = False):
        """Determina las coordenadas de una pared de frente (o contrafrente).

        Args:
            z0: La profundidad sobre el eje Z en la que se encuentra.
            invertir_sentido: Indica si los puntos se tiene que retornar en el sentido inverso. Es util para cuando se
            quiere que la normal al poligono apareza de un lado o del otro.

        Returns:
            Las coordenadas de una pared de frente.
        """
        if self.tipo_cubierta == TipoCubierta.CUATRO_AGUAS:
            return coords_pared_rectangular(
                self.ancho,
                self.altura_alero,
                self.altura_alero,
                z0=z0,
                elevacion=self.elevacion,
                invertir_sentido=invertir_sentido,
            )
        if self.tipo_cubierta != TipoCubierta.DOS_AGUAS:
            if self.tipo_cubierta == TipoCubierta.PLANA:
                altura_der = self.altura_alero
            else:
                altura_der = self.altura_cumbrera
            coords = coords_pared_rectangular(
                self.ancho,
                self.altura_alero,
                altura_der,
                z0=z0,
                elevacion=self.elevacion,
                invertir_sentido=invertir_sentido,
            )
        else:
            coord_cumbrera = (self.ancho / 2, self.altura_cumbrera, z0)
            coords = coords_pared_rectangular(
                self.ancho,
                self.altura_alero,
                self.altura_alero,
                0,
                z0=z0,
                elevacion=self.elevacion,
                invertir_sentido=invertir_sentido,
            )
            coords.insert(2, coord_cumbrera)
        return coords

    def _cubierta_dos_aguas(self, z_inicio: float, z_fin: float):
        """Determina las coordenadas para una cubierta a dos aguas.

        Args:
            z_inicio: El inicio de la cubierta sobre el eje Z.
            z_fin: El fin de la cubierta sobre el eje Z.

        Returns:
            Las coordenadas para cada zona de la cubierta.
        """
        faldon_izq = coords_zona_cubierta(
            (0, self.altura_alero),
            (self.ancho / 2, self.altura_cumbrera),
            z_inicio,
            z_fin,
            dist_eucl=True,
        )
        faldon_der = coords_zona_cubierta(
            (self.ancho, self.altura_alero),
            (self.ancho / 2, self.altura_cumbrera),
            z_inicio,
            z_fin,
            dist_eucl=True,
            invertir_sentido=True,
        )
        return {
            PosicionCubiertaAleroSprfv.BARLOVENTO: faldon_der,
            PosicionCubiertaAleroSprfv.SOTAVENTO: faldon_izq,
        }

    def _cubierta_un_agua(self, z_inicio: float, z_fin: float):
        """Determina las coordenadas para una cubierta a un agua.

        Args:
            z_inicio: El inicio de la cubierta sobre el eje Z.
            z_fin: El fin de la cubierta sobre el eje Z.

        Returns:
            Las coordenadas para cada zona de la cubierta.
        """
        return coords_zona_cubierta(
            (0, self.altura_alero),
            (self.ancho, self.altura_cumbrera),
            z_inicio,
            z_fin,
            dist_eucl=True,
        )

    def _cubierta_plana(self, z_inicio: float, z_fin: float):
        """Determina las coordenadas para una cubierta plana.

        Args:
            z_inicio: El inicio de la cubierta sobre el eje Z.
            z_fin: El fin de la cubierta sobre el eje Z.

        Returns:
            Las coordenadas para cada zona de la cubierta.
        """
        return coords_zona_cubierta(
            (0, self.altura_alero),
            (self.ancho, self.altura_alero),
            z_inicio,
            z_fin,
            dist_eucl=True,
        )


class PresionesSprfvMetodoDireccional(Geometria):
    """PresionesSprfvMetodoDireccional.

    Representa las zonas de presiones para el SPRFV de un edificio. Inicializa los actores, setea las diferentes posiciones
    de la camara y provee los actores correspondientes dependiendo el estado actual de la dirección del viento y otros
    factores.
    """

    def __init__(
        self,
        escena: Escena3D,
        tabla_colores: TablaColores,
        edificio: Edificio,
        crear_actores: bool = True,
    ) -> None:
        """

        Args:
            escena: La escena que junta los actores.
            tabla_colores: La tabla de escalas de colores de la escena general.
            edificio: Una instancia de edificio.
            crear_actores: Indica si se crean los actores al inicializar. Se
                puede desactivar para leer las coordenadas sin armar actores.
        """
        self.actores_paredes = None
        self.actores_cubierta = None
        self.actores_alero = None

        altura_alero = edificio.altura_alero
        altura_cumbrera = edificio.altura_cumbrera
        alero = getattr(edificio.geometria.cubierta, "alero", 0)
        parapeto = getattr(edificio.geometria.cubierta, "parapeto", 0)
        super().__init__(
            escena,
            edificio.ancho,
            edificio.longitud,
            altura_alero,
            altura_cumbrera,
            edificio.tipo_cubierta,
            alero=alero,
            elevacion=edificio.elevacion,
            parapeto=parapeto,
        )

        self.tabla_colores = tabla_colores  # Es usada por el decorador.
        self.filas_cuatro_aguas = tuple(
            edificio.resultados_sprfv.filtrar(zona=ZonaEdificio.CUBIERTA)
        )
        self._zonas_cubierta = edificio.cp.cubierta.sprfv.zonas
        self._zonas_cubierta_normal = self._zonas_cubierta[
            DireccionVientoMetodoDireccionalSprfv.NORMAL
        ]
        if self._zonas_cubierta_normal is not None:
            self._zonas_cubierta_invertida_normal = tuple(
                (self.ancho - inicio, self.ancho - fin)
                for inicio, fin in self._zonas_cubierta_normal
            )

        self.direccion = DireccionVientoMetodoDireccionalSprfv.PARALELO

        if self.tipo_cubierta == TipoCubierta.UN_AGUA:
            self.posicion_cubierta_un_agua = PosicionCubiertaAleroSprfv.SOTAVENTO

        self.normal_como_paralelo = edificio.cp.cubierta.sprfv.normal_como_paralelo

        if crear_actores:
            self.inicializar_actores()

    def obtener_paredes(
        self,
    ) -> dict[ParedEdificioSprfv, ActorPresion | tuple[ActorPresion, ActorPresion]]:
        """Selecciona los actores de paredes en base al tipo de cubierta y la posición de la misma respecto al viento.

        Returns:
            Los actores seleccionados.
        """
        paredes = self.actores_paredes[self.direccion].copy()
        posicion_cubierta_un_agua = getattr(self, "posicion_cubierta_un_agua", None)
        if (
            posicion_cubierta_un_agua == PosicionCubiertaAleroSprfv.BARLOVENTO
            and self.direccion == DireccionVientoMetodoDireccionalSprfv.NORMAL
        ):
            (
                paredes[ParedEdificioSprfv.BARLOVENTO],
                paredes[ParedEdificioSprfv.SOTAVENTO],
            ) = (
                paredes[ParedEdificioSprfv.SOTAVENTO],
                paredes[ParedEdificioSprfv.BARLOVENTO],
            )
        return paredes

    def obtener_cubierta(
        self,
    ) -> (
        tuple[ActorPresion, ...]
        | dict[PosicionCubiertaAleroSprfv, tuple[ActorPresion, ...] | ActorPresion]
        | ActorPresion
    ):
        """Selecciona los actores de cubierta en base al tipo de cubierta y la posición de la misma respecto al viento.

        Returns:
            Los actores seleccionados.
        """
        if (
            self.direccion == DireccionVientoMetodoDireccionalSprfv.NORMAL
            and self.normal_como_paralelo
        ):
            posicion_cubierta = getattr(self, "posicion_cubierta_un_agua", None)
            if posicion_cubierta is not None:
                return self.actores_cubierta[self.direccion][posicion_cubierta]
        return self.actores_cubierta[self.direccion]

    def obtener_alero(
        self,
    ) -> (
        dict[PosicionCubiertaAleroSprfv, tuple[ActorPresion, ...] | ActorPresion]
        | ActorPresion
        | None
    ):
        """Selecciona los actores de alero en base a la posición del viento respecto a la cubierta.

        Returns:
            Los actores seleccionados.
        """
        actores_alero = getattr(self, "actores_alero", None)
        if actores_alero is None:
            return None
        return actores_alero[self.direccion]

    def obtener_parapeto(
        self,
    ) -> dict[ParedEdificioSprfv, ActorPresion] | None:
        """Selecciona los actores del parapeto para la dirección actual.

        El coeficiente del parapeto (Art. 2.4.5) no depende de la dirección:
        en cada una hay un parapeto a barlovento y otro a sotavento, así que
        las bandas se re-etiquetan como las paredes.

        Returns:
            Los actores de las bandas a barlovento y sotavento, o None si el
            edificio no tiene parapeto.
        """
        actores_parapeto = self.actores_parapeto
        if not actores_parapeto:
            return None
        return actores_parapeto[self.direccion]

    @actores_poligonos(crear_atributo=True, presion=True, mostrar=False)
    def paredes(self):
        """Genera los actores de las paredes.

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Returns:
            Las coordenadas para cada pared.
        """
        paredes_paralelo = super().paredes.__wrapped__(self)

        paredes_normal = {
            ParedEdificioSprfv.LATERAL: (
                paredes_paralelo[ParedEdificioSprfv.BARLOVENTO],
                paredes_paralelo[ParedEdificioSprfv.SOTAVENTO],
            ),
            ParedEdificioSprfv.SOTAVENTO: paredes_paralelo[ParedEdificioSprfv.LATERAL][
                0
            ],
            ParedEdificioSprfv.BARLOVENTO: paredes_paralelo[ParedEdificioSprfv.LATERAL][
                1
            ],
        }

        return {
            DireccionVientoMetodoDireccionalSprfv.PARALELO: paredes_paralelo,
            DireccionVientoMetodoDireccionalSprfv.NORMAL: paredes_normal,
        }

    @actores_poligonos(crear_atributo=True, presion=True, mostrar=False)
    def cubierta(self):
        """Genera los actores para la cubierta.

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Returns:
            Las coordenadas para cada zona de la cubierta para cada direccion del viento.
        """
        if self.tipo_cubierta == TipoCubierta.CUATRO_AGUAS:
            return {
                direccion: self._cubierta_cuatro_aguas(direccion)
                for direccion in DireccionVientoMetodoDireccionalSprfv
            }
        return {
            DireccionVientoMetodoDireccionalSprfv.PARALELO: self._cubierta_paralelo_cumbrera(),
            DireccionVientoMetodoDireccionalSprfv.NORMAL: self._cubierta_normal_cumbrera(),
        }

    @actores_poligonos(crear_atributo=True, presion=True, mostrar=False)
    def alero(self):
        """Genera los actores para el o los aleros.

        La función en sí genera las coordenadas para la creación de los actores, que luego son generados por el decorador.

        Returns:
            Las coordenadas el o los aleros.
        """
        if self.tipo_cubierta == TipoCubierta.CUATRO_AGUAS:
            return {}
        alero_func = super().alero.__wrapped__
        alero_normal = alero_func(self, 0, self.longitud)
        bool_cubierta_un_agua = self.tipo_cubierta == TipoCubierta.UN_AGUA
        alero_paralelo = {PosicionCubiertaAleroSprfv.SOTAVENTO: []}
        if not bool_cubierta_un_agua:
            alero_paralelo[PosicionCubiertaAleroSprfv.BARLOVENTO] = []
        for inicio, fin in self._zonas_cubierta[
            DireccionVientoMetodoDireccionalSprfv.PARALELO
        ]:
            alero = alero_func(self, -inicio, -fin)
            try:
                for posicion, coords in alero.items():
                    alero_paralelo[posicion].append(coords)
            except AttributeError:
                alero_paralelo[PosicionCubiertaAleroSprfv.SOTAVENTO].append(alero)
        return {
            DireccionVientoMetodoDireccionalSprfv.PARALELO: alero_paralelo,
            DireccionVientoMetodoDireccionalSprfv.NORMAL: alero_normal,
        }

    @actores_poligonos(crear_atributo=True, presion=True, mostrar=False)
    def parapeto(self):
        """Genera los actores del parapeto para cada dirección del viento.

        El Reglamento da el coeficiente del parapeto a barlovento y del de
        sotavento en cada dirección, así que sólo se dibujan esas dos bandas:
        las frontales y traseras toman esos roles según la dirección.

        Returns:
            Las coordenadas de las bandas de parapeto para cada dirección.
        """
        if not self.parapeto_ or self.tipo_cubierta != TipoCubierta.PLANA:
            return {}
        coords = self._coords_parapeto()
        paralelo = {
            ParedEdificioSprfv.BARLOVENTO: coords[ParedEdificioSprfv.BARLOVENTO],
            ParedEdificioSprfv.SOTAVENTO: coords[ParedEdificioSprfv.SOTAVENTO],
        }
        normal = {
            ParedEdificioSprfv.BARLOVENTO: coords[ParedEdificioSprfv.LATERAL][1],
            ParedEdificioSprfv.SOTAVENTO: coords[ParedEdificioSprfv.LATERAL][0],
        }
        return {
            DireccionVientoMetodoDireccionalSprfv.PARALELO: paralelo,
            DireccionVientoMetodoDireccionalSprfv.NORMAL: normal,
        }

    def inicializar_actores(self) -> None:
        """Inicializa todos los actores."""
        self.paredes()
        self.cubierta()
        self.base()
        if self.alero:
            self.alero()
        if self.parapeto_:
            self.parapeto()

    def volumen(self):
        raise NotImplementedError()

    def _cubierta_cuatro_aguas(self, direccion):
        """Un grupo de polígonos por fila, recortados sobre los faldones reales."""
        caras = cuatro_aguas.faldones(self.ancho, -self.longitud)
        paralelo = direccion == DireccionVientoMetodoDireccionalSprfv.PARALELO
        barlovento, sotavento = (0, 2) if paralelo else (1, 3)
        salida = []
        for fila in self.filas_cuatro_aguas:
            if fila.direccion != direccion:
                continue
            if fila.posicion is not None:
                indices = [
                    barlovento
                    if fila.posicion == PosicionCubiertaAleroSprfv.BARLOVENTO
                    else sotavento
                ]
            else:
                indices = (
                    list(range(4))
                    if self.normal_como_paralelo
                    else ([1, 3] if paralelo else [0, 2])
                )
            poligonos = []
            for i in indices:
                cara = caras[i]
                if fila.rango is not None:
                    inicio, fin = fila.rango
                    if not paralelo:
                        inicio, fin = self.ancho - fin, self.ancho - inicio
                    cara = cuatro_aguas.franja(cara, 1 if paralelo else 0, inicio, fin)
                if cara:
                    poligonos.append(
                        cuatro_aguas.elevar(
                            cara,
                            self.ancho,
                            -self.longitud,
                            self.altura_alero,
                            self.altura_cumbrera,
                        )
                    )
            salida.append(tuple(poligonos))
        return dict(enumerate(salida))

    def _cubierta_paralelo_cumbrera(self):
        """Determina las coordenadas para las zonas de la cubierta con viendo actuando paralelo a la cumbrera.

        Returns:
            Las coordenadas para las zonas de la cubierta con viendo actuando paralelo a la cumbrera.
        """
        coords = []
        cubierta_func = super().cubierta.__wrapped__
        if self.tipo_cubierta == TipoCubierta.DOS_AGUAS:
            dos_aguas_coords = {
                PosicionCubiertaAleroSprfv.BARLOVENTO: [],
                PosicionCubiertaAleroSprfv.SOTAVENTO: [],
            }
            for inicio, fin in self._zonas_cubierta[
                DireccionVientoMetodoDireccionalSprfv.PARALELO
            ]:
                for zona in cubierta_func(self, -inicio, -fin).values():
                    coords.append(zona)
            for barlovento, sotavento in zip(coords[::2], coords[1::2]):
                dos_aguas_coords[PosicionCubiertaAleroSprfv.BARLOVENTO].append(
                    barlovento
                )
                dos_aguas_coords[PosicionCubiertaAleroSprfv.SOTAVENTO].append(sotavento)
            return dos_aguas_coords
        else:
            for inicio, fin in self._zonas_cubierta[
                DireccionVientoMetodoDireccionalSprfv.PARALELO
            ]:
                coords.append(cubierta_func(self, -inicio, -fin))
            return coords

    def _cubierta_normal_cumbrera(self):
        """Determina las coordenadas para las zonas de la cubierta con viendo actuando normal a la cumbrera.

        Returns:
            Las coordenadas para las zonas de la cubierta con viendo actuando normal a la cumbrera.
        """
        if self._zonas_cubierta_normal is None:
            # La longitud de mantiene sin cambiar el signo porque cuando se instancia se pasa el valor como negativo.
            cubierta_func = super().cubierta.__wrapped__
            cubierta = cubierta_func(self, 0, self.longitud)
            return cubierta
        elif self.tipo_cubierta == TipoCubierta.DOS_AGUAS:
            return self._cubierta_dos_aguas_normal_como_paralelo()
        else:
            return self._cubierta_un_agua_plana_normal_como_paralelo()

    def _cubierta_un_agua_plana_normal_como_paralelo(self):
        """Determina las coordenadas para las zonas de la cubierta con viendo actuando normal a la cumbrera para
        cubierta a un agua cuando el viento sobre esta se comporta de la misma forma que si actua paralelo a la cumbrera.

        Returns:
            Las coordenadas para las zonas de la cubierta.
        """
        if self.tipo_cubierta == TipoCubierta.PLANA:
            return (
                coords_zona_cubierta_desde_proyeccion(
                    zona,
                    (self.ancho, self.altura_alero),
                    (0, self.altura_alero),
                    0,
                    self.longitud,
                    invertir_sentido=True,
                )
                for zona in self._zonas_cubierta_invertida_normal
            )
        else:
            coords_cubierta_sotavento = (
                coords_zona_cubierta_desde_proyeccion(
                    zona,
                    (self.ancho, self.altura_cumbrera),
                    (0, self.altura_alero),
                    0,
                    self.longitud,
                    invertir_sentido=True,
                )
                for zona in self._zonas_cubierta_invertida_normal
            )
            coords_cubierta_barlovento = (
                coords_zona_cubierta_desde_proyeccion(
                    zona,
                    (0, self.altura_alero),
                    (self.ancho, self.altura_cumbrera),
                    0,
                    self.longitud,
                )
                for zona in self._zonas_cubierta_normal
            )
            return {
                PosicionCubiertaAleroSprfv.SOTAVENTO: coords_cubierta_sotavento,
                PosicionCubiertaAleroSprfv.BARLOVENTO: coords_cubierta_barlovento,
            }

    def _cubierta_dos_aguas_normal_como_paralelo(self):
        """Determina las coordenadas para las zonas de la cubierta con viendo actuando normal a la cumbrera para
        cubierta a dos aguas cuando el viento sobre esta se comporta de la misma forma que si actua paralelo a la
        cumbrera.

        Returns:
            Las coordenadas para las zonas de la cubierta.
        """
        mitad_ancho = self.ancho / 2
        zonas_faldon_der = (
            (inicio, fin)
            for (inicio, fin) in self._zonas_cubierta_invertida_normal
            if fin >= mitad_ancho
        )
        zonas_faldon_izq = (
            (inicio, fin)
            for (inicio, fin) in self._zonas_cubierta_invertida_normal
            if inicio <= mitad_ancho
        )
        coords_faldon_der = tuple(
            coords_zona_cubierta_desde_proyeccion(
                zona,
                (self.ancho, self.altura_alero),
                (mitad_ancho, self.altura_cumbrera),
                0,
                self.longitud,
                invertir_sentido=True,
            )
            for zona in zonas_faldon_der
        )
        coords_faldon_izq = tuple(
            coords_zona_cubierta_desde_proyeccion(
                zona,
                (0, self.altura_alero),
                (mitad_ancho, self.altura_cumbrera),
                0,
                self.longitud,
                invertir_sentido=True,
            )
            for zona in zonas_faldon_izq
        )
        return coords_faldon_der + coords_faldon_izq


class PresionesComponentes(Geometria):
    """PresionesComponentes.

    Representa las zonas de presiones para el los componentes de un edificio. Inicializa los actores, setea las diferentes
    posiciones de la camara.
    """

    def __init__(
        self,
        escena: Escena3D,
        tabla_colores: TablaColores,
        edificio: Edificio,
        crear_actores: bool = True,
    ) -> None:
        """

        Args:
            escena: La escena que junta los actores.
            tabla_colores: La tabla de escalas de colores de la escena general.
            edificio: Una instancia de Edificio.
            crear_actores: Indica si se crean los actores al inicializar. Se
                puede desactivar para leer las coordenadas sin armar actores.
        """
        altura_alero = edificio.altura_alero
        altura_cumbrera = edificio.altura_cumbrera
        alero = getattr(edificio.geometria.cubierta, "alero", 0)
        parapeto = getattr(edificio.geometria.cubierta, "parapeto", 0)
        super().__init__(
            escena,
            edificio.ancho,
            edificio.longitud,
            altura_alero,
            altura_cumbrera,
            edificio.tipo_cubierta,
            alero=alero,
            elevacion=edificio.elevacion,
            parapeto=parapeto,
        )
        self.tabla_colores = tabla_colores
        self._distancia_a = edificio.cp.paredes.componentes.distancia_a
        self._referencia_cubierta = None
        self._distancias_zonas_cubierta = None
        try:
            if edificio.componentes_cubierta:
                self._referencia_cubierta = edificio.cp.cubierta.componentes.referencia
                self._distancias_zonas_cubierta = (
                    edificio.cp.cubierta.componentes.distancias_zonas
                )
        except ErrorLineamientos:
            self._referencia_cubierta = None
        self._distancias_esquina_parapeto = None
        parapeto_cp = getattr(edificio.cp, "parapeto", None)
        if parapeto_cp is not None:
            self._distancias_esquina_parapeto = (
                parapeto_cp.componentes.distancias_esquina
            )
        self.actores_parapeto = {}
        if crear_actores:
            self.inicializar_actores()

    def _crear_actor(self, poligono: Poligono) -> ActorPresion:
        """Crea un actor de presión para un polígono de zona.

        Args:
            poligono: El polígono de la zona.

        Returns:
            El actor creado.
        """
        return ActorPresion(
            self.escena,
            poligono=poligono,
            tabla_colores=self.tabla_colores,
            presion=True,
            mostrar=True,
        )

    def _recortar_zonas_faldon(
        self, dict_poligonos: dict, normal_origen: dict
    ) -> defaultdict:
        """Recorta las zonas de cada faldón contra el plano de la pared.

        Args:
            dict_poligonos: Los polígonos de cada zona, agrupados por faldón.
            normal_origen: La normal y el origen del plano de recorte de cada faldón.

        Returns:
            Los polígonos recortados, indexados por zona.
        """
        recortados = defaultdict(list)
        for faldon, zonas in dict_poligonos.items():
            normal, origen = normal_origen[faldon]
            for zona, poligonos in zonas.items():
                for poligono in poligonos:
                    clip = recortar_poligono(poligono, origen, normal)
                    if clip is not None:
                        recortados[zona].append(clip)
        return recortados

    def _coords_alero(self) -> defaultdict:
        """Los polígonos del alero, recortados contra el plano de la pared e indexados por zona.

        Returns:
            Los polígonos recortados por zona. Vacío si el Reglamento no da lineamientos para la cubierta.
        """
        if self._referencia_cubierta is None:
            return defaultdict(list)
        coords = self._seleccionar_cubierta_por_faldon()
        dict_poligonos = aplicar_func_recursivamente(coords, crear_poligono)
        return self._recortar_zonas_faldon(
            dict_poligonos,
            {
                "faldon izq": ((-1, 0, 0), (0, 0, 0)),
                "faldon der": ((1, 0, 0), (self.ancho, 0, 0)),
            },
        )

    def alero(self):
        """Genera los actores del alero, indexados por zona."""
        self.actores_alero = defaultdict(list)
        for zona, poligonos in self._coords_alero().items():
            for poligono in poligonos:
                self.actores_alero[zona].append(self._crear_actor(poligono))

    def _coords_cubierta(self) -> defaultdict | dict:
        """Los polígonos de las zonas de la cubierta, recortados contra el plano de la pared e indexados por zona.

        Returns:
            Los polígonos recortados por zona. Sin recortar ni indexar por zona si el Reglamento no da lineamientos
            para los componentes de cubierta.
        """
        if self.tipo_cubierta == TipoCubierta.CUATRO_AGUAS:
            return self._coords_cuatro_aguas_componentes()
        dict_poligonos = aplicar_func_recursivamente(
            self._seleccionar_cubierta(), crear_poligono
        )
        if self._referencia_cubierta is None:
            return dict_poligonos
        return self._recortar_zonas_faldon(
            dict_poligonos,
            {
                "faldon izq": ((1, 0, 0), (0, 0, 0)),
                "faldon der": ((-1, 0, 0), (self.ancho, 0, 0)),
            },
        )

    def _coords_cuatro_aguas_componentes(self):
        """Zonas de cuatro aguas, con los mismos enums que las filas de C&R."""
        caras = cuatro_aguas.faldones(self.ancho, -self.longitud)
        if self._referencia_cubierta is None:
            return tuple(
                crear_poligono(
                    cuatro_aguas.elevar(
                        c,
                        self.ancho,
                        -self.longitud,
                        self.altura_alero,
                        self.altura_cumbrera,
                    )
                )
                for c in caras
            )
        if self._referencia_cubierta == "Tabla C 5.3-2":
            d = tuple(min(v, self.ancho / 2) for v in self._distancias_zonas_cubierta)
            rectangulos = _rectangulos_tabla_c_5_3_2(self.ancho, -self.longitud, *d)
            zonas = defaultdict(list)
            for zona, rangos in rectangulos.items():
                for (xi, xf), (ti, tf) in rangos:
                    if xf <= xi or tf <= ti:
                        continue
                    for cara in caras:
                        clip = cuatro_aguas.franja(
                            cuatro_aguas.franja(cara, 0, xi, xf), 1, ti, tf
                        )
                        if clip:
                            zonas[zona].append(clip)
        elif self._referencia_cubierta == "Figura 5.4-1":
            raise ErrorLineamientos(
                "Geometría de C&R de cuatro aguas con h > 20 m aún no implementada."
            )
        else:
            zonas = cuatro_aguas.zonas_componentes(
                self.ancho, -self.longitud, self._distancia_a
            )
        return {
            zona: [
                crear_poligono(
                    cuatro_aguas.elevar(
                        c,
                        self.ancho,
                        -self.longitud,
                        self.altura_alero,
                        self.altura_cumbrera,
                    )
                )
                for c in clips
            ]
            for zona, clips in zonas.items()
        }

    # TODO - CORREGIR (No me gusta como quedó este método.)
    def cubierta(self):
        """Genera los actores de la cubierta, indexados por zona."""
        coords = self._coords_cubierta()
        if self._referencia_cubierta is None:
            self.actores_cubierta = aplicar_func_recursivamente(
                coords, self._crear_actor
            )
        else:
            self.actores_cubierta = defaultdict(list)
            for zona, poligonos in coords.items():
                for poligono in poligonos:
                    self.actores_cubierta[zona].append(self._crear_actor(poligono))

    @actores_poligonos(crear_atributo=True, presion=True, mostrar=True)
    def paredes(self):
        dict_paredes = super().paredes.__wrapped__(self)
        dict_paredes["lateral_izq"], dict_paredes["lateral_der"] = dict_paredes.pop(
            ParedEdificioSprfv.LATERAL
        )
        coords = defaultdict(list)
        for pared in dict_paredes.values():
            for zona, coords_pared in pared.items():
                coords[zona].append(coords_pared)
        return dict_paredes

    def obtener_cubierta(self):
        return self.actores_cubierta

    def obtener_paredes(self):
        return self.actores_paredes

    def obtener_alero(self):
        return self.actores_alero

    def obtener_parapeto(self):
        """Los actores del parapeto, indexados por caso de carga y segmento.

        Returns:
            Un diccionario con la banda del Caso de carga A (parapeto a
            barlovento, pared frontal) y la del Caso B (parapeto a sotavento,
            pared trasera), cada una partida en sus tramos de borde y de
            esquina. Vacío si el edificio no tiene parapeto.
        """
        return self.actores_parapeto

    def inicializar_actores(self) -> None:
        """Inicializa los actores."""
        # if self._referencia_cubierta is not None:
        self.cubierta()
        # else:
        #     super().cubierta(0, self.longitud)
        self.paredes()
        self.base()
        if self.alero_:
            self.alero()
        self.parapeto()

    def _segmentos_parapeto(self, esquina: float):
        """Los tramos en que se parte la banda del parapeto.

        Args:
            esquina: El largo del tramo de esquina que define la figura de la
                cara posterior.

        Returns:
            Pares de zona del parapeto y rango de X de cada tramo. Cuando el
            ancho no alcanza a dos esquinas, la banda entera es esquina.
        """
        if self.ancho <= 2 * esquina:
            return ((ZonaParapeto.ESQUINA, 0.0, self.ancho),)
        return (
            (ZonaParapeto.ESQUINA, 0.0, esquina),
            (ZonaParapeto.BORDE, esquina, self.ancho - esquina),
            (ZonaParapeto.ESQUINA, self.ancho - esquina, self.ancho),
        )

    def _coords_parapeto(self) -> dict:
        """Los polígonos del parapeto, indexados por pared y por zona del parapeto.

        Returns:
            Un diccionario con la banda del Caso de carga A (parapeto a
            barlovento, pared frontal) y la del Caso B (parapeto a sotavento,
            pared trasera), cada una partida en sus tramos de borde y de
            esquina. Vacío si el edificio no tiene parapeto.
        """
        if self._distancias_esquina_parapeto is None:
            return {}
        casos = (
            (
                ParedEdificioSprfv.BARLOVENTO,
                0,
                self._distancias_esquina_parapeto[0],
                True,
            ),
            (
                ParedEdificioSprfv.SOTAVENTO,
                self.longitud,
                self._distancias_esquina_parapeto[1],
                False,
            ),
        )
        coords = {}
        for pared, z0, esquina, invertir_sentido in casos:
            zonas = defaultdict(list)
            for zona_parapeto, x0, x1 in self._segmentos_parapeto(esquina):
                zonas[zona_parapeto].append(
                    Poligono(self._banda_parapeto(x0, x1, z0, invertir_sentido))
                )
            coords[pared] = dict(zonas)
        return coords

    def parapeto(self):
        """Genera los actores del parapeto.

        El Caso de carga A (parapeto a barlovento) va sobre la pared frontal
        y el Caso B (parapeto a sotavento) sobre la trasera; en cada una la
        cara posterior ve la zona de borde en el tramo central y la de
        esquina en los extremos.
        """
        self.actores_parapeto = {}
        for pared, zonas in self._coords_parapeto().items():
            self.actores_parapeto[pared] = {
                zona: [self._crear_actor(poligono) for poligono in poligonos]
                for zona, poligonos in zonas.items()
            }

    def _pared_frente(self, z0, invertir_sentido=False):
        """Determina las coordenadas de una pared de frente (o contrafrente).

        Args:
            z0: La profundidad sobre el eje Z en la que se encuentra.
            invertir_sentido: Indica si los puntos se tiene que retornar en el sentido inverso. Es util para cuando se
            quiere que la normal al poligono apareza de un lado o del otro.

        Returns:
            Las coordenadas de una pared de frente.
        """
        altura_final = self.altura_alero
        if self.tipo_cubierta in (TipoCubierta.PLANA, TipoCubierta.CUATRO_AGUAS):
            punto_interseccion_distancia_a_con_cubierta_inicial = (
                punto_interseccion_distancia_a_con_cubierta_final
            ) = self.altura_alero
        elif self.tipo_cubierta == TipoCubierta.DOS_AGUAS:
            origen, fin = (0, self.altura_alero), (self.ancho / 2, self.altura_cumbrera)
            punto_interseccion_distancia_a_con_cubierta_inicial = (
                punto_interseccion_distancia_a_con_cubierta_final
            ) = proyeccion_punto_horizontal_sobre_cubierta(
                self._distancia_a, origen, fin
            )[1]
        else:
            altura_final = self.altura_cumbrera
            origen, fin = (0, self.altura_alero), (self.ancho, self.altura_cumbrera)
            punto_interseccion_distancia_a_con_cubierta_inicial = (
                proyeccion_punto_horizontal_sobre_cubierta(
                    self._distancia_a, origen, fin
                )[1]
            )
            punto_interseccion_distancia_a_con_cubierta_final = (
                proyeccion_punto_horizontal_sobre_cubierta(
                    self.ancho - self._distancia_a, origen, fin
                )[1]
            )
        zonas_5 = (
            coords_pared_rectangular(
                self._distancia_a,
                self.altura_alero,
                punto_interseccion_distancia_a_con_cubierta_inicial,
                z0=z0,
                elevacion=self.elevacion,
                invertir_sentido=invertir_sentido,
            ),
            coords_pared_rectangular(
                self._distancia_a,
                punto_interseccion_distancia_a_con_cubierta_final,
                altura_final,
                x0=self.ancho - self._distancia_a,
                z0=z0,
                elevacion=self.elevacion,
                invertir_sentido=invertir_sentido,
            ),
        )
        zona_4 = coords_pared_rectangular(
            self.ancho - 2 * self._distancia_a,
            punto_interseccion_distancia_a_con_cubierta_inicial,
            punto_interseccion_distancia_a_con_cubierta_final,
            x0=self._distancia_a,
            z0=z0,
            elevacion=self.elevacion,
            invertir_sentido=invertir_sentido,
        )
        if self.tipo_cubierta == TipoCubierta.DOS_AGUAS:
            zona_4.insert(2, (self.ancho / 2, self.altura_cumbrera, z0))
        return {
            ZonaComponenteParedEdificio.CUATRO: zona_4,
            ZonaComponenteParedEdificio.CINCO: zonas_5,
        }

    def _pared_lateral(self, x0, altura, invertir_sentido=False):
        """Determina las coordenadas de una pared lateral.

        Args:
            x0: La profundidad sobre el eje X en la que se encuentra.
            altura: La altura de la pared
            invertir_sentido: Indica si los puntos se tiene que retornar en el sentido inverso. Es util para cuando se
            quiere que la normal al poligono apareza de un lado o del otro.

        Returns:
            Las coordenadas de una pared lateral.
        """
        zona_4 = coords_pared_rectangular(
            self.longitud + 2 * self._distancia_a,  # La longitud es negativa
            altura,
            altura,
            x0=-self._distancia_a,
            z0=x0,
            elevacion=self.elevacion,
            sobre_eje_z=True,
            invertir_sentido=invertir_sentido,
        )
        zonas_5 = (
            coords_pared_rectangular(
                -self._distancia_a,
                altura,
                altura,
                x0=0,
                z0=x0,
                elevacion=self.elevacion,
                sobre_eje_z=True,
                invertir_sentido=invertir_sentido,
            ),
            coords_pared_rectangular(
                -self._distancia_a,
                altura,
                altura,
                x0=self.longitud + self._distancia_a,  # La longitud es negativa
                z0=x0,
                elevacion=self.elevacion,
                sobre_eje_z=True,
                invertir_sentido=invertir_sentido,
            ),
        )
        return {
            ZonaComponenteParedEdificio.CUATRO: zona_4,
            ZonaComponenteParedEdificio.CINCO: zonas_5,
        }

    def _seleccionar_cubierta_por_faldon(self):
        """Las zonas de cubierta separadas por faldón, para recortar el alero.

        Returns:
            Las coordenadas de las zonas de la tabla que corresponda.
        """
        if self.tipo_cubierta == TipoCubierta.UN_AGUA:
            if self._referencia_cubierta == "Tabla C 5.3-2":
                return self._cubierta_tabla_c_5_3_2_para_un_agua()
            if self._referencia_cubierta == "Figura 5.3-5A":
                return self._cubierta_tabla_c_5_3_5a()
            if self._referencia_cubierta == "Figura 5.3-5B":
                return self._cubierta_tabla_c_5_3_5b()
            if self._referencia_cubierta == "Figura 5.4-1":
                return self._cubierta_figura_5_4_1()
            return {}
        if self._referencia_cubierta == "Tabla C 5.3-2":
            return self._cubierta_tabla_c_5_3_2()
        if self._referencia_cubierta in ("Tabla C 5.3-3", "Tabla C 5.3-4"):
            return self._cubierta_tabla_c_5_3_3()
        if self._referencia_cubierta == "Tabla C 5.3-5":
            return self._cubierta_tabla_c_5_3_5()
        if self._referencia_cubierta == "Figura 5.4-1":
            return self._cubierta_figura_5_4_1()
        return {}

    def _seleccionar_cubierta(self):
        if self._referencia_cubierta is None:
            return super().cubierta.__wrapped__(self, 0, self.longitud)
        if self.tipo_cubierta == TipoCubierta.UN_AGUA:
            if self._referencia_cubierta == "Tabla C 5.3-2":
                return self._cubierta_tabla_c_5_3_2_para_un_agua()
            if self._referencia_cubierta == "Figura 5.3-5A":
                return self._cubierta_tabla_c_5_3_5a()
            if self._referencia_cubierta == "Figura 5.3-5B":
                return self._cubierta_tabla_c_5_3_5b()
            if self._referencia_cubierta == "Figura 5.4-1":
                return self._cubierta_figura_5_4_1()
            return {}
        if self._referencia_cubierta == "Tabla C 5.3-2":
            return self._cubierta_tabla_c_5_3_2()
        if self._referencia_cubierta in ("Tabla C 5.3-3", "Tabla C 5.3-4"):
            return self._cubierta_tabla_c_5_3_3()
        if self._referencia_cubierta == "Tabla C 5.3-5":
            return self._cubierta_tabla_c_5_3_5()
        if self._referencia_cubierta == "Figura 5.4-1":
            return self._cubierta_figura_5_4_1()
        return {}

    def _cubierta_figura_5_4_1(self):
        """Determina las coordenadas de las zonas de la Figura 5.4-1.

        La Figura 5.4-1 reparte las
        zonas con la distancia "a": la Zona 3 es la franja de "a" de ancho de
        los bordes perimetrales (la "L" que corre por las paredes y el borde
        de la cumbrera), la Zona 2 la franja de "2a" que le sigue y la Zona 1
        el interior. Los rectángulos se arman en planta y se parten en la
        cumbrera para proyectarlos sobre cada faldón.

        Returns:
            Las coordenadas de las zonas de cada faldón.
        """
        es_cubierta_un_agua = self.tipo_cubierta == TipoCubierta.UN_AGUA

        mitad_ancho = self.ancho / 2
        punto_mitad = (mitad_ancho, self.altura_cumbrera)

        if es_cubierta_un_agua:
            punto_mitad = (mitad_ancho, (self.altura_cumbrera + self.altura_alero) / 2)

        if self.alero_:
            punto_alero_inicio = tuple(
                punto_sobre_vector(-self.alero_, (0, self.altura_alero), punto_mitad)
            )
            punto_alero_fin = (
                self.ancho + abs(punto_alero_inicio[0]),
                punto_alero_inicio[1],
            )
        else:
            punto_alero_inicio = (0, self.altura_alero)
            punto_alero_fin = (self.ancho, self.altura_alero)

        if es_cubierta_un_agua:
            punto_alero_fin = (self.ancho, self.altura_cumbrera)

        dos_distancia_a = 2 * self._distancia_a

        zonas_z = (
            (0, -self._distancia_a),
            (-self._distancia_a, -dos_distancia_a),
            (-dos_distancia_a, self.longitud + dos_distancia_a),
            (self.longitud + dos_distancia_a, self.longitud + self._distancia_a),
            (self.longitud + self._distancia_a, self.longitud),
        )

        inicio = punto_alero_inicio[0]
        fin = punto_alero_fin[0]

        a_inicial_1 = inicio + self._distancia_a
        a_inicial_2 = inicio + dos_distancia_a
        a_final_1 = fin - self._distancia_a
        a_final_2 = fin - dos_distancia_a

        zonas_x = (
            (inicio, a_inicial_1),
            (inicio, a_inicial_2),
            (a_inicial_1, a_inicial_2),
            (a_inicial_2, mitad_ancho),
            (mitad_ancho, a_final_2),
            (a_final_2, a_final_1),
            (a_final_2, fin),
            (a_final_1, fin),
        )

        zonas_3_extremo_izq = zonas_x[1:2]
        zonas_3_extremo_der = zonas_x[6:7]
        zonas_3_centro_izq = zonas_x[:1]
        zonas_3_centro_der = zonas_x[-1:]
        zonas_2_centro_izq = zonas_3_centro_izq
        zonas_2_centro_der = zonas_3_centro_der
        zonas_2_extremo_izq = zonas_x[3:4]
        zonas_2_extremo_der = zonas_x[4:5]
        zona_1_izq = (a_inicial_1, mitad_ancho)
        zona_1_der = (mitad_ancho, a_final_1)

        coords_zonas_3_faldon_izq = []
        coords_zonas_3_faldon_der = []
        for i, (z_inicio, z_fin) in enumerate(zonas_z[:2] + zonas_z[3:]):
            if i in (0, 3):
                zonas_x_izq = zonas_3_extremo_izq
                zonas_x_der = zonas_3_extremo_der
            else:
                zonas_x_izq = zonas_3_centro_izq
                zonas_x_der = zonas_3_centro_der
            for zona in zonas_x_izq:
                coords_zonas_3_faldon_izq.append(
                    coords_zona_cubierta_desde_proyeccion(
                        zona, punto_alero_inicio, punto_mitad, z_inicio, z_fin
                    )
                )
            for zona in zonas_x_der:
                coords_zonas_3_faldon_der.append(
                    coords_zona_cubierta_desde_proyeccion(
                        zona, punto_mitad, punto_alero_fin, z_inicio, z_fin
                    )
                )

        coords_zonas_2_faldon_izq = []
        coords_zonas_2_faldon_der = []
        for i, (z_inicio, z_fin) in enumerate(
            zonas_z[:1] + zonas_z[2:3] + zonas_z[-1:]
        ):
            if i == 1:
                zonas_x_izq = zonas_2_centro_izq
                zonas_x_der = zonas_2_centro_der
            else:
                zonas_x_izq = zonas_2_extremo_izq
                zonas_x_der = zonas_2_extremo_der
            for zona in zonas_x_izq:
                coords_zonas_2_faldon_izq.append(
                    coords_zona_cubierta_desde_proyeccion(
                        zona, punto_alero_inicio, punto_mitad, z_inicio, z_fin
                    )
                )
            for zona in zonas_x_der:
                coords_zonas_2_faldon_der.append(
                    coords_zona_cubierta_desde_proyeccion(
                        zona, punto_mitad, punto_alero_fin, z_inicio, z_fin
                    )
                )
        coords_zona_1_faldon_izq = coords_zona_cubierta_desde_proyeccion(
            zona_1_izq,
            punto_alero_inicio,
            punto_mitad,
            -self._distancia_a,
            self.longitud + self._distancia_a,
        )
        coords_zona_1_faldon_der = coords_zona_cubierta_desde_proyeccion(
            zona_1_der,
            punto_mitad,
            punto_alero_fin,
            -self._distancia_a,
            self.longitud + self._distancia_a,
        )

        coords_faldon_izq = {
            ZonaComponenteCubiertaEdificio.TRES: coords_zonas_3_faldon_izq,
            ZonaComponenteCubiertaEdificio.DOS: coords_zonas_2_faldon_izq,
            ZonaComponenteCubiertaEdificio.UNO: (coords_zona_1_faldon_izq,),
        }
        coords_faldon_der = {
            ZonaComponenteCubiertaEdificio.TRES: coords_zonas_3_faldon_der,
            ZonaComponenteCubiertaEdificio.DOS: coords_zonas_2_faldon_der,
            ZonaComponenteCubiertaEdificio.UNO: (coords_zona_1_faldon_der,),
        }
        return {"faldon izq": coords_faldon_izq, "faldon der": coords_faldon_der}

    def _cubierta_tabla_c_5_3_3(self):
        """Determina las coordenadas de las zonas de las Figuras 5.3-2B y C.

        La Tabla C 5.3-3 (Figura 5.3-2B) y la Tabla C 5.3-4 (Figura 5.3-2C)
        reparten las zonas de la misma forma.

        Cada faldón se divide en un listón de ancho "a" junto a la cumbrera y
        un campo que llega hasta el borde exterior del voladizo si existe
        (Nota 7). Las Zonas 3 son los cuadrados a×a de la cumbrera en las
        cabeceras; las Zonas 2 son el listón de cumbrera del tramo central -que
        conecta las dos Zonas 3- y los cuadrados a×a de la cabecera junto al
        borde; la Zona 1 es el resto. Los rectángulos se arman en planta y se
        parten en la cumbrera para proyectarlos sobre cada faldón.

        Returns:
            Las coordenadas de las zonas de cada faldón.
        """
        mitad_ancho = self.ancho / 2
        punto_mitad = (mitad_ancho, self.altura_cumbrera)

        if self.alero_:
            punto_alero_inicio = tuple(
                punto_sobre_vector(-self.alero_, (0, self.altura_alero), punto_mitad)
            )
            punto_alero_fin = (
                self.ancho + abs(punto_alero_inicio[0]),
                punto_alero_inicio[1],
            )
        else:
            punto_alero_inicio = (0, self.altura_alero)
            punto_alero_fin = (self.ancho, self.altura_alero)

        inicio = punto_alero_inicio[0]
        ancho_total = punto_alero_fin[0] - inicio
        profundidad = -self.longitud  # La longitud es negativa.

        x_cumbrera = mitad_ancho - inicio

        # Si el edificio es chico los listones solapan, así que la distancia
        # "a" se recorta a la mitad de la menor dimensión en planta.
        mitad_menor_dimension = min(ancho_total, profundidad) / 2
        a = min(self._distancia_a, mitad_menor_dimension)

        # Franjas de cabecera (a de profundidad) y tramo central.
        gable = (0, a)
        centro = (a, profundidad - a)
        gable_trasero = (profundidad - a, profundidad)
        # Listón de cumbrera y campos de borde.
        cumbrera = (x_cumbrera - a, x_cumbrera + a)
        borde_izq = (0, x_cumbrera - a)
        borde_der = (x_cumbrera + a, ancho_total)

        rectangulos_zonas = {
            ZonaComponenteCubiertaEdificio.TRES: [
                (cumbrera, gable),
                (cumbrera, gable_trasero),
            ],
            ZonaComponenteCubiertaEdificio.DOS: [
                (cumbrera, centro),
                (borde_izq, gable),
                (borde_izq, gable_trasero),
                (borde_der, gable),
                (borde_der, gable_trasero),
            ],
            ZonaComponenteCubiertaEdificio.UNO: [
                (borde_izq, centro),
                (borde_der, centro),
            ],
        }

        coords_faldon_izq = defaultdict(list)
        coords_faldon_der = defaultdict(list)
        for zona, rectangulos in rectangulos_zonas.items():
            for (x_inicio, x_fin), (z_inicio, z_fin) in rectangulos:
                if x_fin - x_inicio < TOLERANCIA or z_fin - z_inicio < TOLERANCIA:
                    continue
                faldones = (
                    (
                        coords_faldon_izq,
                        (x_inicio, min(x_fin, x_cumbrera)),
                        punto_alero_inicio,
                        punto_mitad,
                    ),
                    (
                        coords_faldon_der,
                        (max(x_inicio, x_cumbrera), x_fin),
                        punto_mitad,
                        punto_alero_fin,
                    ),
                )
                for coords, (x_faldon_inicio, x_faldon_fin), origen, fin in faldones:
                    if x_faldon_fin - x_faldon_inicio < TOLERANCIA:
                        continue
                    coords[zona].append(
                        coords_zona_cubierta_desde_proyeccion(
                            (inicio + x_faldon_inicio, inicio + x_faldon_fin),
                            origen,
                            fin,
                            -z_inicio,
                            -z_fin,
                        )
                    )
        return {
            "faldon izq": dict(coords_faldon_izq),
            "faldon der": dict(coords_faldon_der),
        }

    def _cubierta_tabla_c_5_3_5(self):
        """Determina las coordenadas de las zonas de la Figura 5.3-2D.

        Cada faldón se divide en dos bandas de profundidad "a" junto a los
        bordes de cabecera y un campo central que llega hasta el borde
        exterior del voladizo si existe (Nota 7). Las Zonas 3 son los
        cuadrados a×a de las esquinas; las Zonas 2 el resto de esas bandas -el
        tramo que corre entre la esquina y la cumbrera-; la Zona 1 el campo
        central. Los rectángulos se arman en planta y se parten en la cumbrera
        para proyectarlos sobre cada faldón.

        Returns:
            Las coordenadas de las zonas de cada faldón.
        """
        mitad_ancho = self.ancho / 2
        punto_mitad = (mitad_ancho, self.altura_cumbrera)

        if self.alero_:
            punto_alero_inicio = tuple(
                punto_sobre_vector(-self.alero_, (0, self.altura_alero), punto_mitad)
            )
            punto_alero_fin = (
                self.ancho + abs(punto_alero_inicio[0]),
                punto_alero_inicio[1],
            )
        else:
            punto_alero_inicio = (0, self.altura_alero)
            punto_alero_fin = (self.ancho, self.altura_alero)

        inicio = punto_alero_inicio[0]
        ancho_total = punto_alero_fin[0] - inicio
        profundidad = -self.longitud  # La longitud es negativa.

        x_cumbrera = mitad_ancho - inicio

        # Si el edificio es chico las bandas se solapan, así que la distancia
        # "a" se recorta a la mitad de la menor dimensión en planta.
        mitad_menor_dimension = min(ancho_total, profundidad) / 2
        a = min(self._distancia_a, mitad_menor_dimension)

        # Bandas de cabecera (a de profundidad) y campo central.
        banda_delantera = (0, a)
        campo_central = (a, profundidad - a)
        banda_trasera = (profundidad - a, profundidad)
        # Esquinas y tramo medio entre esquina y cumbrera.
        esquina_izq = (0, a)
        tramo_izq = (a, x_cumbrera)
        tramo_der = (x_cumbrera, ancho_total - a)
        esquina_der = (ancho_total - a, ancho_total)

        rectangulos_zonas = {
            ZonaComponenteCubiertaEdificio.TRES: [
                (esquina_izq, banda_delantera),
                (esquina_izq, banda_trasera),
                (esquina_der, banda_delantera),
                (esquina_der, banda_trasera),
            ],
            ZonaComponenteCubiertaEdificio.DOS: [
                (tramo_izq, banda_delantera),
                (tramo_izq, banda_trasera),
                (tramo_der, banda_delantera),
                (tramo_der, banda_trasera),
            ],
            ZonaComponenteCubiertaEdificio.UNO: [
                ((0, ancho_total), campo_central),
            ],
        }

        coords_faldon_izq = defaultdict(list)
        coords_faldon_der = defaultdict(list)
        for zona, rectangulos in rectangulos_zonas.items():
            for (x_inicio, x_fin), (z_inicio, z_fin) in rectangulos:
                if x_fin - x_inicio < TOLERANCIA or z_fin - z_inicio < TOLERANCIA:
                    continue
                faldones = (
                    (
                        coords_faldon_izq,
                        (x_inicio, min(x_fin, x_cumbrera)),
                        punto_alero_inicio,
                        punto_mitad,
                    ),
                    (
                        coords_faldon_der,
                        (max(x_inicio, x_cumbrera), x_fin),
                        punto_mitad,
                        punto_alero_fin,
                    ),
                )
                for coords, (x_faldon_inicio, x_faldon_fin), origen, fin in faldones:
                    if x_faldon_fin - x_faldon_inicio < TOLERANCIA:
                        continue
                    coords[zona].append(
                        coords_zona_cubierta_desde_proyeccion(
                            (inicio + x_faldon_inicio, inicio + x_faldon_fin),
                            origen,
                            fin,
                            -z_inicio,
                            -z_fin,
                        )
                    )
        return {
            "faldon izq": dict(coords_faldon_izq),
            "faldon der": dict(coords_faldon_der),
        }

    def _inicio_alero_cubierta_un_agua(self):
        """El punto de inicio del faldón único de una cubierta a un agua.

        La cumbrera de una cubierta a un agua está del lado de la pared
        derecha y el alero del lado de la izquierda, así que el faldón arranca
        en el borde exterior del voladizo si existe (Nota 7) y sube hasta
        (ancho, altura de cumbrera).

        Returns:
            El punto de inicio del faldón.
        """
        if self.alero_:
            return tuple(
                punto_sobre_vector(
                    -self.alero_,
                    (0, self.altura_alero),
                    (self.ancho, self.altura_cumbrera),
                )
            )
        return (0, self.altura_alero)

    def _faldon_un_agua(
        self,
        rectangulos_zonas,
        punto_alero_inicio,
        inicio,
    ):
        """Proyecta los rectángulos en planta sobre el faldón único.

        La cubierta a un agua tiene un solo faldón, sin cumbrera central, así
        que cada rectángulo en planta se proyecta completo sobre el plano que
        definen el punto de inicio (a la altura de alero) y el de fin (a la
        altura de cumbrera, en x = ancho). Se devuelve bajo la clave "faldon
        izq" para que cubierta() y alero() recorten contra el plano de la
        pared: el techo queda con x >= 0 y el voladizo con x <= 0.

        Args:
            rectangulos_zonas: Los rectángulos en planta por zona.
            punto_alero_inicio: El punto de inicio del faldón.
            inicio: La coordenada x del punto de inicio en planta.

        Returns:
            Las coordenadas de las zonas de la cubierta.
        """
        coords = defaultdict(list)
        for zona, rectangulos in rectangulos_zonas.items():
            for (x_inicio, x_fin), (z_inicio, z_fin) in rectangulos:
                if x_fin - x_inicio < TOLERANCIA or z_fin - z_inicio < TOLERANCIA:
                    continue
                coords[zona].append(
                    coords_zona_cubierta_desde_proyeccion(
                        (inicio + x_inicio, inicio + x_fin),
                        punto_alero_inicio,
                        (self.ancho, self.altura_cumbrera),
                        -z_inicio,
                        -z_fin,
                    )
                )
        return {"faldon izq": dict(coords)}

    def _cubierta_tabla_c_5_3_5a(self):
        """Determina las coordenadas de las zonas de la Figura 5.3-5A.

        La cubierta a un agua para 3° < ángulo <= 10° reparte las zonas así:
        las Zonas 3' y 2' están contra el
        borde de la cumbrera (el de la pared derecha) y las Zonas 3 y 2 contra
        el borde del alero. La Zona 3 son los cuadrados de 2a de lado de las
        esquinas del alero; la Zona 3' los de la cumbrera, pero de 4a de
        profundidad; la Zona 2 la franja de ancho a que corre entre las dos
        Zonas 3; la Zona 2' el resto de la franja perimetral; la Zona 1 el
        campo interior. Los rectángulos se arman en planta y se proyectan
        sobre el faldón único.

        Returns:
            Las coordenadas de las zonas de la cubierta.
        """
        punto_alero_inicio = self._inicio_alero_cubierta_un_agua()
        inicio = punto_alero_inicio[0]
        ancho_total = self.ancho - inicio
        profundidad = -self.longitud  # La longitud es negativa.

        # Si el edificio es chico las bandas se solapan, así que la distancia
        # "a" se recorta a la mitad de la menor dimensión en planta.
        mitad_menor_dimension = min(ancho_total, profundidad) / 2
        a = min(self._distancia_a, mitad_menor_dimension)

        dos_a = 2 * a
        cuatro_a = 4 * a

        rectangulos_zonas = {
            ZonaComponenteCubiertaEdificio.TRES_PRIMA: [
                ((ancho_total - dos_a, ancho_total), (0, cuatro_a)),
                (
                    (ancho_total - dos_a, ancho_total),
                    (profundidad - cuatro_a, profundidad),
                ),
            ],
            ZonaComponenteCubiertaEdificio.DOS_PRIMA: [
                ((dos_a, ancho_total - dos_a), (0, dos_a)),
                (
                    (dos_a, ancho_total - dos_a),
                    (profundidad - dos_a, profundidad),
                ),
                (
                    (ancho_total - dos_a, ancho_total),
                    (cuatro_a, profundidad - cuatro_a),
                ),
            ],
            ZonaComponenteCubiertaEdificio.TRES: [
                ((0, dos_a), (0, dos_a)),
                ((0, dos_a), (profundidad - dos_a, profundidad)),
            ],
            ZonaComponenteCubiertaEdificio.DOS: [
                ((0, a), (dos_a, profundidad - dos_a)),
            ],
            ZonaComponenteCubiertaEdificio.UNO: [
                ((a, ancho_total - dos_a), (dos_a, profundidad - dos_a)),
            ],
        }

        return self._faldon_un_agua(rectangulos_zonas, punto_alero_inicio, inicio)

    def _cubierta_tabla_c_5_3_5b(self):
        """Determina las coordenadas de las zonas de la Figura 5.3-5B.

        La cubierta a un agua para 10° < ángulo <= 30° reparte las zonas así:
        la Zona 3 son los
        rectángulos de 2a de ancho y 4a de profundidad contra la cumbrera en
        las cabeceras; la Zona 2 la franja perimetral del resto -las dos
        bandas de "a" de los bordes testeros, el tramo de cumbrera entre las
        Zonas 3 y la franja de "a" a todo lo largo del alero-; la Zona 1 el
        campo interior. Los rectángulos se arman en planta y se proyectan
        sobre el faldón único.

        Returns:
            Las coordenadas de las zonas de la cubierta.
        """
        punto_alero_inicio = self._inicio_alero_cubierta_un_agua()
        inicio = punto_alero_inicio[0]
        ancho_total = self.ancho - inicio
        profundidad = -self.longitud  # La longitud es negativa.

        # Si el edificio es chico las bandas se solapan, así que la distancia
        # "a" se recorta a la mitad de la menor dimensión en planta.
        mitad_menor_dimension = min(ancho_total, profundidad) / 2
        a = min(self._distancia_a, mitad_menor_dimension)

        dos_a = 2 * a
        cuatro_a = 4 * a

        rectangulos_zonas = {
            ZonaComponenteCubiertaEdificio.TRES: [
                ((ancho_total - dos_a, ancho_total), (0, cuatro_a)),
                (
                    (ancho_total - dos_a, ancho_total),
                    (profundidad - cuatro_a, profundidad),
                ),
            ],
            ZonaComponenteCubiertaEdificio.DOS: [
                ((a, ancho_total - dos_a), (0, a)),
                ((a, ancho_total - dos_a), (profundidad - a, profundidad)),
                (
                    (ancho_total - dos_a, ancho_total),
                    (cuatro_a, profundidad - cuatro_a),
                ),
                ((0, a), (0, profundidad)),
            ],
            ZonaComponenteCubiertaEdificio.UNO: [
                ((a, ancho_total - dos_a), (a, profundidad - a)),
            ],
        }

        return self._faldon_un_agua(rectangulos_zonas, punto_alero_inicio, inicio)

    def _cubierta_tabla_c_5_3_2_para_un_agua(self):
        """Determina las coordenadas de las zonas de la Figura 5.3-2A a un agua.

        La Nota 5 de la Figura 5.3-5A envía las cubiertas a un agua con ángulo
        <= 3° a la Figura 5.3-2A. Las zonas son las mismas de
        _cubierta_tabla_c_5_3_2, pero proyectadas sobre el faldón único, sin
        partir en la cumbrera.

        Returns:
            Las coordenadas de las zonas de la cubierta.
        """
        punto_alero_inicio = self._inicio_alero_cubierta_un_agua()
        inicio = punto_alero_inicio[0]
        ancho_total = self.ancho - inicio
        profundidad = -self.longitud  # La longitud es negativa.

        # Si el edificio es chico las franjas se solapan, así que se recortan a
        # la mitad de la menor dimensión en planta.
        mitad_menor_dimension = min(ancho_total, profundidad) / 2
        zona_3, zona_2, zona_1 = (
            min(distancia, mitad_menor_dimension)
            for distancia in self._distancias_zonas_cubierta
        )

        rectangulos_zonas = _rectangulos_tabla_c_5_3_2(
            ancho_total, profundidad, zona_3, zona_2, zona_1
        )

        return self._faldon_un_agua(rectangulos_zonas, punto_alero_inicio, inicio)

    def _cubierta_tabla_c_5_3_2(self):
        """Determina las coordenadas de las zonas de la Figura 5.3-2A.

        Las distancias se miden desde el borde de la cubierta -desde el borde
        exterior del voladizo si existe, Nota 7-: la Zona 3 es una "L" de 0,2h
        de espesor que corre 0,6h sobre cada borde desde la esquina, la Zona 2
        el resto de la franja perimetral de 0,6h, la Zona 1 la franja que le
        sigue (hasta 1,2h) y la Zona 1' el interior. Los rectángulos se arman
        en planta y después se parten en la cumbrera para proyectarlos sobre
        cada faldón.

        Returns:
            Las coordenadas de las zonas de cada faldón.
        """
        mitad_ancho = self.ancho / 2
        punto_mitad = (mitad_ancho, self.altura_cumbrera)

        if self.alero_:
            punto_alero_inicio = tuple(
                punto_sobre_vector(-self.alero_, (0, self.altura_alero), punto_mitad)
            )
            punto_alero_fin = (
                self.ancho + abs(punto_alero_inicio[0]),
                punto_alero_inicio[1],
            )
        else:
            punto_alero_inicio = (0, self.altura_alero)
            punto_alero_fin = (self.ancho, self.altura_alero)

        inicio = punto_alero_inicio[0]
        ancho_total = punto_alero_fin[0] - inicio
        profundidad = -self.longitud  # La longitud es negativa.

        # Si el edificio es chico las franjas se solapan, así que se recortan a
        # la mitad de la menor dimensión en planta.
        mitad_menor_dimension = min(ancho_total, profundidad) / 2
        zona_3, zona_2, zona_1 = (
            min(distancia, mitad_menor_dimension)
            for distancia in self._distancias_zonas_cubierta
        )

        rectangulos_zonas = _rectangulos_tabla_c_5_3_2(
            ancho_total, profundidad, zona_3, zona_2, zona_1
        )

        x_cumbrera = mitad_ancho - inicio
        coords_faldon_izq = defaultdict(list)
        coords_faldon_der = defaultdict(list)
        for zona, rectangulos in rectangulos_zonas.items():
            for (x_inicio, x_fin), (z_inicio, z_fin) in rectangulos:
                if x_fin - x_inicio < TOLERANCIA or z_fin - z_inicio < TOLERANCIA:
                    continue
                faldones = (
                    (
                        coords_faldon_izq,
                        (x_inicio, min(x_fin, x_cumbrera)),
                        punto_alero_inicio,
                        punto_mitad,
                    ),
                    (
                        coords_faldon_der,
                        (max(x_inicio, x_cumbrera), x_fin),
                        punto_mitad,
                        punto_alero_fin,
                    ),
                )
                for coords, (x_faldon_inicio, x_faldon_fin), origen, fin in faldones:
                    if x_faldon_fin - x_faldon_inicio < TOLERANCIA:
                        continue
                    coords[zona].append(
                        coords_zona_cubierta_desde_proyeccion(
                            (inicio + x_faldon_inicio, inicio + x_faldon_fin),
                            origen,
                            fin,
                            -z_inicio,
                            -z_fin,
                        )
                    )
        return {
            "faldon izq": dict(coords_faldon_izq),
            "faldon der": dict(coords_faldon_der),
        }
