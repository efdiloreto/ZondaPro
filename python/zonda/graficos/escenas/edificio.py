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

"""Contiene clases destinadas a representar las escenas para las diferentes configuraciones de un edificio. Estas escenas
interactuan con los directores para actualizar su vista dependiendo de diferentes factores.

Las presiones se leen de la tabla de resultados del núcleo: cada actor busca su
fila por clave, en vez de recorrer una estructura anidada cuya forma dependía de
las condicionales del Reglamento.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from zonda.enums import (
    DireccionVientoMetodoDireccionalSprfv,
    ParedEdificioSprfv,
    PosicionCubiertaAleroSprfv,
    TipoCubierta,
    TipoPresionComponentesParedesCubierta,
    TipoPresionCubiertaBarloventoSprfv,
    ZonaComponenteCubiertaEdificio,
    ZonaComponenteParedEdificio,
    ZonaEdificio,
)
from zonda.graficos.actores import ActorBarraEscala, ActorTexto2D
from zonda.graficos.colores import TablaColores
from zonda.graficos.directores import edificio as directores_edificio
from zonda.graficos.directores.utils_iter import aplicar_func_recursivamente
from zonda.graficos.escenas.base import PresionesMixin
from zonda.unidades import convertir_unidad

if TYPE_CHECKING:
    from zonda.cirsoc import Edificio
    from zonda.cirsoc.resultados import FilaEdificio
    from zonda.enums import Unidad
    from zonda.graficos.escena import Escena3D


class PresionesSprfvMetodoDireccional(PresionesMixin):
    """PresionesSprfvMetodoDireccional.

    Representa la escena de la visualización de presiones del viento sobre el SPRFV un edificio utilizando el método
    direccional.
    """

    def __init__(
        self,
        escena: Escena3D,
        edificio: Edificio,
        unidad: Unidad,
    ) -> None:
        """

        Args:
            escena: La escena que junta los actores y los publica a la vista.
            edificio: Una instancia de Edificio.
            unidad: La unidad en las que se muestran las presiones.
        """
        self.escena = escena
        self.unidad = unidad

        self.alturas_presiones_frente = (
            edificio.geometria.alturas_alero
            if edificio.tipo_cubierta == TipoCubierta.CUATRO_AGUAS
            else edificio.geometria.alturas
        ).tolist()
        self.alturas_presiones_lateral = edificio.geometria.alturas_alero.tolist()

        resultados = edificio.resultados_sprfv

        self._paredes = resultados.filtrar(zona=ZonaEdificio.PAREDES).indexar(
            "direccion", "pared"
        )
        self._cubierta = resultados.filtrar(zona=ZonaEdificio.CUBIERTA).indexar(
            "direccion", "posicion", "caso"
        )
        self._alero = resultados.filtrar(zona=ZonaEdificio.ALERO).indexar(
            "direccion", "posicion", "caso"
        )
        # El parapeto no depende de la dirección: el mismo parapeto toma el
        # rol de barlovento o de sotavento en cada una.
        self._parapeto = resultados.filtrar(zona=ZonaEdificio.PARAPETO).indexar("pared")

        # La pared a barlovento tiene una presión por altura.
        self._barlovento_por_altura = {
            direccion: {fila.q.altura: fila for fila in filas}
            for (direccion, pared), filas in self._paredes.items()
            if pared is ParedEdificioSprfv.BARLOVENTO
        }

        tabla_colores = TablaColores(
            *(
                convertir_unidad(presion, self.unidad)
                for presion in resultados.min_max()
            )
        )

        self._barra_escala = ActorBarraEscala(self.escena, tabla_colores, self.unidad)

        self._titulo = ActorTexto2D(self.escena)

        self.director = directores_edificio.PresionesSprfvMetodoDireccional(
            self.escena, tabla_colores, edificio
        )

        # Preseteo de alturas barlovento iniciales. Como todos los parametros son definidos inicialmente por el metodo
        # "cambiar_direccion_viento" es necesario esten asignadas estas alturas para poder actualizar la pared barlovento.

        self.alturas_presion_barlovento = {
            DireccionVientoMetodoDireccionalSprfv.PARALELO: self.alturas_presiones_frente[
                -1
            ]
        }
        posicion_cubierta_un_agua = getattr(
            self.director, "posicion_cubierta_un_agua", None
        )
        if posicion_cubierta_un_agua is not None:
            self._posicion_cubierta_un_agua_actual = posicion_cubierta_un_agua
            self.alturas_presion_barlovento[
                DireccionVientoMetodoDireccionalSprfv.NORMAL
            ] = {
                PosicionCubiertaAleroSprfv.SOTAVENTO: self.alturas_presiones_frente[-1],
                PosicionCubiertaAleroSprfv.BARLOVENTO: self.alturas_presiones_lateral[
                    -1
                ],
            }
        else:
            self.alturas_presion_barlovento[
                DireccionVientoMetodoDireccionalSprfv.NORMAL
            ] = self.alturas_presiones_lateral[-1]

        # Preseteo del indice de la presión interna actual (0 es positivo y 1 es negativo)
        self._gcpi_actual = 0
        self._textos_presion_interna = ("+", "-")

        # Preseteo del caso a cubierta barlovento con angulo > 10°.
        self._tipo_presion_cubierta_barlovento = (
            TipoPresionCubiertaBarloventoSprfv.NEGATIVA
        )
        self._caso_cubierta_barlovento = any(
            clave[2] is not None for clave in self._cubierta
        )

        if hasattr(self.director, "posicion_cubierta_un_agua"):
            self._posicion_cubierta_un_agua_actual = (
                self.director.posicion_cubierta_un_agua
            )

        # Inicialización de variables internas que serán actualizadas cuando los métodos correspondientes sean llamados.
        self._actores_actuales_paredes = self._actores_actuales_cubierta = None
        self._actores_actuales_parapeto: dict | None = None
        self._direccion_actual = None
        if self._alero:
            self._actores_actuales_alero = None
        self._alturas_actuales_presion_barlovento = None

        self._actores_presion = self.escena.actores_presion

    def actualizar_gcpi(self, indice_gcpi: int) -> None:
        """Actualiza el factor de presión interna actual para todos los actores.

        Args:
            indice_gcpi: 0 es presión interna positiva y 1 es presión interna negativa.
        """
        self._gcpi_actual = indice_gcpi
        self._actualizar_paredes_sotavento_lateral()
        self._actualizar_cubierta()
        self._actualizar_titulo()

    def actualizar_direccion_viento(
        self, direccion: DireccionVientoMetodoDireccionalSprfv
    ) -> None:
        """Actualiza la dirección del viento actual y los actores de la escena para esa dirección.

        Args:
            direccion: La dirección a la que se actualiza la escena.
        """
        self._direccion_actual = direccion
        self.director.direccion = direccion
        self._alturas_actuales_presion_barlovento = self.alturas_presion_barlovento[
            direccion
        ]
        self._actualizar_paredes_sotavento_lateral(regenerar_actores=True)
        self._actualizar_cubierta(regenerar_actores=True)
        if self._alero:
            self._actualizar_alero(regenerar_actores=True)
        self._actualizar_parapeto()
        self._actualizar_titulo()

    def actualizar_posicion_cubierta_un_agua(
        self, posicion: PosicionCubiertaAleroSprfv
    ) -> None:
        """Actualiza las presiones de la cubierta a un agua respecto para la nueva posición respecto al viento.

        Se debe utilizar cuando el tipo de cubierta es a un agua y la dirección del viento es normal a la cumbrera.

        Args:
            posicion: La posición de la cubierta respecto al viento para la que se actualizan las presiones.
        """
        self.director.posicion_cubierta_un_agua = (
            self._posicion_cubierta_un_agua_actual
        ) = posicion
        self._actualizar_paredes_sotavento_lateral(regenerar_actores=True)

        # Si la cubierta con viento normal se comporta como paralelo (angulo < 10°), se tienen que regenerar los actores
        # de cubierta ya que cambian las zonas.
        self._actualizar_cubierta(
            regenerar_actores=self._esta_zonificada(self._cubierta)
        )
        if self._alero:
            self._actualizar_alero()
        self._actualizar_titulo()

    def actualizar_presion_cubierta_inclinada(
        self, presion: TipoPresionCubiertaBarloventoSprfv
    ) -> None:
        """Actualiza las presiones del faldón de cubierta que corresponde a la posición de barlovento respecto al viento.

        Se debe utilizar cuando el tipo de cubierta es a un agua o dos aguas, el angulo de la misma es >=10° y
        la dirección del viento es normal a la cumbrera.

        Args:
            presion: La presión al que se actualiza la presión de la cubierta a barlovento.
        """
        self._tipo_presion_cubierta_barlovento = presion
        self._actualizar_cubierta()
        if self._alero:
            self._actualizar_alero()
        self._actualizar_titulo()

    def actualizar_altura_pared_barlovento(self, altura) -> None:
        """Actualiza la altura a la que se calcula la presión sobre la pared a barlovento.

        Args:
            altura: La altura a la que actualizar la presión.
        """
        actor = self._actores_actuales_paredes[ParedEdificioSprfv.BARLOVENTO]
        if (
            self._direccion_actual == DireccionVientoMetodoDireccionalSprfv.NORMAL
            and hasattr(self, "_posicion_cubierta_un_agua_actual")
        ):
            self.alturas_presion_barlovento[self._direccion_actual][
                self._posicion_cubierta_un_agua_actual
            ] = altura
        else:
            self.alturas_presion_barlovento[self._direccion_actual] = altura
        fila = self._barlovento_por_altura[self._direccion_actual][altura]
        actor.asignar_presion(
            fila.presion(self._gcpi_actual),
            str_extra=f"({altura:.2f} m)",
            unidad=self.unidad,
            fila=fila,
        )

    def _esta_zonificada(self, indice: dict) -> bool:
        """Indica si la superficie está dividida en zonas para la dirección actual.

        Es lo que antes se preguntaba al cálculo con ``normal_como_paralelo``:
        ahora se desprende de las claves de las propias filas.

        Args:
            indice: El índice de filas de la superficie.

        Returns:
            True si hay filas por zona en vez de por posición.
        """
        return (self._direccion_actual, None, None) in indice

    def _fila_superficie(
        self, indice: dict, posicion: PosicionCubiertaAleroSprfv
    ) -> FilaEdificio:
        """La fila de una posición de cubierta o alero para la dirección actual.

        Args:
            indice: El índice de filas de la superficie.
            posicion: La posición respecto al viento.

        Returns:
            La fila correspondiente. Si la superficie a barlovento tiene dos
            casos de presión, se devuelve la del caso actual.
        """
        clave = (
            self._direccion_actual,
            posicion,
            self._tipo_presion_cubierta_barlovento,
        )
        if clave in indice:
            return indice[clave].unica()
        return indice[(self._direccion_actual, posicion, None)].unica()

    def _actualizar_paredes_sotavento_lateral(self, regenerar_actores=False) -> None:
        """Actualiza los actores y presiones para las paredes sotavento y laterales.

        Args:
            regenerar_actores: Indica si los actores deben ser regenerados. Si es False, los actores no se cambian pero
            se actualiza la presión sobre los mismos.
        """
        if regenerar_actores:
            if self._actores_actuales_paredes is not None:
                aplicar_func_recursivamente(
                    self._actores_actuales_paredes, lambda _actor: _actor.ocultar()
                )
            self._actores_actuales_paredes = self.director.obtener_paredes()
        for pared, actores in self._actores_actuales_paredes.items():
            if pared == ParedEdificioSprfv.BARLOVENTO:
                if regenerar_actores:
                    actores.mostrar()
                continue
            fila = self._paredes[(self._direccion_actual, pared)].unica()
            presion = fila.presion(self._gcpi_actual)
            if pared == ParedEdificioSprfv.LATERAL:
                for actor in actores:
                    actor.asignar_presion(presion, unidad=self.unidad, fila=fila)
            else:
                actores.asignar_presion(presion, unidad=self.unidad, fila=fila)

    def _actualizar_cubierta(self, regenerar_actores=False) -> None:
        """Actualiza los actores y presiones para la cubierta.

        Args:
            regenerar_actores: Indica si los actores deben ser regenerados. Si es False, los actores no se cambian pero
            se actualiza la presión sobre los mismos.
        """
        if self.director.tipo_cubierta == TipoCubierta.CUATRO_AGUAS:
            aplicar_func_recursivamente(
                self.director.actores_cubierta, lambda actor: actor.ocultar()
            )
            filas_hip = [
                f
                for f in self.director.filas_cuatro_aguas
                if f.direccion == self._direccion_actual
            ]
            grupos = cast(dict, self.director.actores_cubierta)[self._direccion_actual]
            for fila, actores in zip(filas_hip, grupos.values(), strict=True):
                caso = fila.caso
                if fila.posicion is None and caso is None:
                    caso = TipoPresionCubiertaBarloventoSprfv.NEGATIVA
                if caso is not None and caso != self._tipo_presion_cubierta_barlovento:
                    continue
                for actor in actores:
                    actor.asignar_presion(
                        fila.presion(self._gcpi_actual), unidad=self.unidad, fila=fila
                    )
            return
        if regenerar_actores:
            if self._actores_actuales_cubierta is not None:
                aplicar_func_recursivamente(
                    self._actores_actuales_cubierta, lambda actor: actor.ocultar()
                )
            self._actores_actuales_cubierta = self.director.obtener_cubierta()
        if self._esta_zonificada(self._cubierta):
            filas = self._cubierta.get(
                (
                    self._direccion_actual,
                    None,
                    self._tipo_presion_cubierta_barlovento,
                )
            )
            if filas is None:
                filas = self._cubierta[(self._direccion_actual, None, None)]
            for i, fila in enumerate(filas):
                presion = fila.presion(self._gcpi_actual)
                try:
                    # Cubierta a dos aguas: cada zona tiene barlovento y sotavento.
                    for actores in self._actores_actuales_cubierta.values():
                        actores[i].asignar_presion(
                            presion, unidad=self.unidad, fila=fila
                        )
                except AttributeError:
                    self._actores_actuales_cubierta[i].asignar_presion(
                        presion, unidad=self.unidad, fila=fila
                    )
            return
        if self.director.tipo_cubierta == TipoCubierta.UN_AGUA:
            fila = self._fila_superficie(
                self._cubierta, self._posicion_cubierta_un_agua_actual
            )
            self._actores_actuales_cubierta.asignar_presion(
                fila.presion(self._gcpi_actual), unidad=self.unidad, fila=fila
            )
            return
        for posicion, actor in self._actores_actuales_cubierta.items():
            fila = self._fila_superficie(self._cubierta, posicion)
            actor.asignar_presion(
                fila.presion(self._gcpi_actual), unidad=self.unidad, fila=fila
            )

    def _actualizar_parapeto(self) -> None:
        """Actualiza las bandas del parapeto para la dirección actual.

        El coeficiente del parapeto (Art. 2.4.5) no depende de la dirección ni
        del signo de la presión interna: las filas se indexan por pared y el
        mismo valor sirve en las dos direcciones.
        """
        if self._actores_actuales_parapeto is not None:
            aplicar_func_recursivamente(
                self._actores_actuales_parapeto, lambda actor: actor.ocultar()
            )
        self._actores_actuales_parapeto = self.director.obtener_parapeto()
        if self._actores_actuales_parapeto is None:
            return
        for pared, actor in self._actores_actuales_parapeto.items():
            filas = self._parapeto.get(pared)
            if filas is None:
                continue
            fila = filas.unica()
            actor.asignar_presion(fila.pos, unidad=self.unidad, fila=fila)

    def _actualizar_alero(self, regenerar_actores=False) -> None:
        """Actualiza los actores y presiones para los aleros.

        El alero es una superficie abierta: no lleva presión interna, así que la
        presión no depende del GC~pi~ actual.

        Args:
            regenerar_actores: Indica si los actores deben ser regenerados. Si es False, los actores no se cambian pero
            se actualiza la presión sobre los mismos.
        """
        if regenerar_actores:
            if self._actores_actuales_alero is not None:
                aplicar_func_recursivamente(
                    self._actores_actuales_alero, lambda x: x.ocultar()
                )
            self._actores_actuales_alero = self.director.obtener_alero()
        if self._esta_zonificada(self._alero):
            filas = self._alero[(self._direccion_actual, None, None)]
            for i, fila in enumerate(filas):
                for alero in self._actores_actuales_alero.values():
                    alero[i].asignar_presion(fila.pos, unidad=self.unidad, fila=fila)
            return
        if self.director.tipo_cubierta == TipoCubierta.UN_AGUA:
            fila = self._fila_superficie(
                self._alero, self._posicion_cubierta_un_agua_actual
            )
            self._actores_actuales_alero.asignar_presion(
                fila.pos, unidad=self.unidad, fila=fila
            )
            return
        for posicion, actor in self._actores_actuales_alero.items():
            fila = self._fila_superficie(self._alero, posicion)
            actor.asignar_presion(fila.pos, unidad=self.unidad, fila=fila)

    def _actualizar_titulo(self) -> None:
        """Actualiza el título de la escena."""
        texto = f"Viento {self._direccion_actual.value.capitalize()} a la Cumbrera"
        texto += f" ({self._textos_presion_interna[self._gcpi_actual]}GCpi)"
        if (
            self._direccion_actual == DireccionVientoMetodoDireccionalSprfv.NORMAL
            or self.director.tipo_cubierta == TipoCubierta.CUATRO_AGUAS
        ):
            posicion_cubierta_un_agua = getattr(
                self, "_posicion_cubierta_un_agua_actual", None
            )
            if posicion_cubierta_un_agua is not None:
                texto += f" - Cubierta a {posicion_cubierta_un_agua.value.capitalize()}"
            # Cuando la cubierta está zonificada (ángulo < 10°) el caso de
            # presión aplica a toda la superficie, no sólo a barlovento.
            if (
                posicion_cubierta_un_agua != PosicionCubiertaAleroSprfv.SOTAVENTO
                or self._esta_zonificada(self._cubierta)
            ) and self._caso_cubierta_barlovento:
                texto += f" - Caso {self._tipo_presion_cubierta_barlovento.value}"

        self._titulo.setear_texto(texto)


class PresionesComponentes(PresionesMixin):
    """PresionesComponentes.

    Representa la escena de la visualización de presiones del viento sobre los componentes y revestimientos de un
    edificio.
    """

    def __init__(
        self,
        escena: Escena3D,
        edificio: Edificio,
        unidad: Unidad,
    ) -> None:
        """

        Args:
            escena: La escena que junta los actores y los publica a la vista.
            edificio: Una instancia de Edificio.
            unidad: La unidad en las que se muestran las presiones.
        """
        self.escena = escena
        self.unidad = unidad

        self._componentes_paredes = edificio.componentes_paredes
        self._componentes_cubierta = edificio.componentes_cubierta

        resultados = edificio.resultados_componentes
        filas_paredes = resultados.filtrar(zona=ZonaEdificio.PAREDES)
        filas_cubierta = resultados.filtrar(zona=ZonaEdificio.CUBIERTA)
        filas_alero = resultados.filtrar(zona=ZonaEdificio.ALERO)
        filas_parapeto = resultados.filtrar(zona=ZonaEdificio.PARAPETO)

        # El signo entra en la clave porque una zona puede tener a la vez fila
        # negativa y positiva (Fig. 5.3-2A, Nota 5, con parapeto).
        self._paredes = filas_paredes.indexar(
            "componente", "zona_componente", "tipo_presion"
        )
        self._cubierta = filas_cubierta.indexar(
            "componente", "zona_componente", "tipo_presion"
        )
        self._alero = filas_alero.indexar("componente", "zona_componente")
        self._parapeto = filas_parapeto.indexar("pared", "zona_parapeto")

        # Con la Figura 5.4-1 (h > 20 m) las paredes se evalúan con qz a cada altura
        # (Nota 4), así que la misma clave agrupa varias filas y el valor
        # mostrado depende de la altura elegida.
        self.por_altura_paredes = any(
            len(filas) > 1 for filas in self._paredes.values()
        )

        tabla_colores = TablaColores(
            *(
                convertir_unidad(presion, self.unidad)
                for presion in resultados.min_max()
            )
        )

        self._barra_escala = ActorBarraEscala(self.escena, tabla_colores, self.unidad)

        self._titulo = ActorTexto2D(self.escena)

        self.director = directores_edificio.PresionesComponentes(
            self.escena, tabla_colores, edificio
        )

        self._actores_paredes = self.director.obtener_paredes()
        if not filas_paredes:
            aplicar_func_recursivamente(
                self._actores_paredes, lambda actor: actor.flecha.ocultar()
            )

        self._actores_cubierta = self.director.obtener_cubierta()
        if not filas_cubierta:
            aplicar_func_recursivamente(
                self._actores_cubierta, lambda actor: actor.flecha.ocultar()
            )

        self._actores_alero = self.director.obtener_alero()
        if not filas_alero and self._actores_alero is not None:
            aplicar_func_recursivamente(
                self._actores_alero, lambda actor: actor.flecha.ocultar()
            )

        self._actores_parapeto = self.director.obtener_parapeto()

        self._gcpi_actual = 0
        self._textos_presion_interna = ("+", "-")

        self._tipo_presion_componente_actual = (
            TipoPresionComponentesParedesCubierta.NEGATIVA
        )
        self._componente_actual_pared = self._componente_actual_cubierta = None
        alturas_paredes = self.alturas_presiones_paredes
        self._altura_paredes_actual = alturas_paredes[-1] if alturas_paredes else None
        self._actualizar_parapeto()

        self._actores_presion = self.escena.actores_presion

    @property
    def alturas_presiones_paredes(self) -> tuple[float, ...]:
        """Las alturas a las que se evalúan las paredes.

        Con la Figura 5.4-1 (h > 20 m) las paredes se evalúan con qz a cada
        altura de la estructura (Nota 4), en los dos modos del signo.

        Returns:
            Las alturas, de menor a mayor. Vacío si las paredes no varían con
            la altura.
        """
        alturas = {fila.q.altura for filas in self._paredes.values() for fila in filas}
        return tuple(sorted(alturas))

    def actualizar_gcpi(self, indice_gcpi: int) -> None:
        """Actualiza el factor de presión interna actual para todos los actores.

        Args:
            indice_gcpi: 0 es presión interna positiva y 1 es presión interna negativa.
        """
        self._gcpi_actual = indice_gcpi
        if self._componentes_paredes is not None:
            self._actualizar_paredes()
        if self._componentes_cubierta is not None:
            self._actualizar_cubierta()
        self._actualizar_parapeto()
        self._actualizar_titulo()

    def actualizar_tipo_presion(
        self, tipo_presion: TipoPresionComponentesParedesCubierta
    ) -> None:
        """Actualiza el tipo de presión para los actores de paredes y cubierta.

        Args:
            tipo_presion: El tipo de presión a actualizar.
        """
        self._tipo_presion_componente_actual = tipo_presion
        if self._componentes_paredes is not None:
            self._actualizar_paredes()
        if self._componentes_cubierta is not None:
            self._actualizar_cubierta()
        self._actualizar_titulo()

    def actualizar_componente_pared(self, componente: str) -> None:
        """Actualiza el componente para las paredes.

        Args:
            componente: El nombre del componente.
        """
        self._componente_actual_pared = componente
        self._actualizar_paredes()
        self._actualizar_titulo()

    def actualizar_componente_cubierta(self, componente: str) -> None:
        """Actualiza el componente para la cubierta.

        Args:
            componente: El nombre del componente.
        """
        self._componente_actual_cubierta = componente
        self._actualizar_cubierta()
        if self._alero:
            self._actualizar_alero()
        self._actualizar_titulo()

    def actualizar_altura_paredes(self, altura: float) -> None:
        """Actualiza la altura a la que se evalúan las paredes.

        Con la Figura 5.4-1 (h > 20 m) las paredes se evalúan con qz a la
        altura elegida (Nota 4), tanto los valores positivos como los
        negativos.

        Args:
            altura: La altura a la que actualizar la presión.
        """
        self._altura_paredes_actual = altura
        if self._componentes_paredes is not None:
            self._actualizar_paredes()
        self._actualizar_titulo()

    def _actualizar_paredes(self) -> None:
        """Actualiza las presiones de los actores de paredes."""
        por_altura = self.por_altura_paredes
        str_extra = ""
        if por_altura and self._altura_paredes_actual is not None:
            str_extra = f"({self._altura_paredes_actual:.2f} m)"
        for zonas in self._actores_paredes.values():
            for zona, actores in zonas.items():
                filas = self._filas_zona(
                    self._paredes,
                    (self._componente_actual_pared,),
                    zona,
                    ZonaComponenteParedEdificio.TODAS,
                )
                if filas is None:
                    continue
                presion, fila = self._presion_y_fila_paredes(filas, por_altura)
                if zona == ZonaComponenteParedEdificio.CINCO:
                    for actor in actores:
                        actor.asignar_presion(
                            presion=presion,
                            unidad=self.unidad,
                            str_extra=str_extra,
                            fila=fila,
                        )
                else:
                    actores.asignar_presion(
                        presion=presion,
                        unidad=self.unidad,
                        str_extra=str_extra,
                        fila=fila,
                    )

    def _presion_y_fila_paredes(
        self, filas: Any, por_altura: bool
    ) -> tuple[float, Any]:
        """La presión de las filas de una zona de pared, con su fila.

        Con la Figura 5.4-1 (h > 20 m) las paredes traen una fila por altura y
        se toma la de la altura actual; el resto de los casos tiene una única
        fila.

        Args:
            filas: La tabla de filas de la zona para el tipo de presión actual.
            por_altura: Si el valor depende de la altura.

        Returns:
            La presión y la fila que la produjo, para el tipo de presión
            interna actual.
        """
        if not por_altura or len(filas) == 1:
            fila = filas.unica()
            return fila.presion(self._gcpi_actual), fila
        por_altura_filas = {fila.q.altura: fila for fila in filas}
        fila = por_altura_filas[self._altura_paredes_actual]
        return fila.presion(self._gcpi_actual), fila

    def _filas_zona(
        self,
        indice: dict,
        clave_previa: tuple,
        zona: ZonaComponenteParedEdificio | ZonaComponenteCubiertaEdificio,
        zona_todas: ZonaComponenteParedEdificio | ZonaComponenteCubiertaEdificio,
    ) -> Any | None:
        """Las filas de una zona para el tipo de presión actual.

        El valor positivo suele ser único para todas las zonas y viajar en la
        zona "todas", pero puede ser propio de la zona cuando el Reglamento lo
        distingue (Fig. 5.3-2A, Nota 5, con parapeto), así que se busca primero
        la zona y después la de respaldo.

        Args:
            indice: El índice de filas de la superficie.
            clave_previa: Las claves que van antes de la zona.
            zona: La zona del actor.
            zona_todas: La zona "todas" del enum de la superficie.

        Returns:
            Lo que guarde el índice para esa clave -una `Tabla` de filas-, o
            ninguno si la zona no tiene valor para este signo.
        """
        tipo_presion = self._tipo_presion_componente_actual
        filas = indice.get((*clave_previa, zona, tipo_presion))
        if filas is not None:
            return filas
        return indice.get((*clave_previa, zona_todas, tipo_presion))

    def _actualizar_cubierta(self) -> None:
        """Actualiza las presiones de los actores de cubierta."""
        for zona, actores in self._actores_cubierta.items():
            filas = self._filas_zona(
                self._cubierta,
                (self._componente_actual_cubierta,),
                zona,
                ZonaComponenteCubiertaEdificio.TODAS,
            )
            if filas is None:
                continue
            fila = filas.unica()
            presion = fila.presion(self._gcpi_actual)
            try:
                for actor in actores:
                    actor.asignar_presion(
                        presion=presion, unidad=self.unidad, fila=fila
                    )
            except TypeError:
                actores.asignar_presion(presion=presion, unidad=self.unidad, fila=fila)

    def _actualizar_alero(self) -> None:
        """Actualiza las presiones de los actores del alero.

        El alero no lleva presión interna ni valor de presión positiva: cada
        zona muestra su propio valor.
        """
        for zona, actores in self._actores_alero.items():
            filas = self._alero.get((self._componente_actual_cubierta, zona))
            if filas is None:
                continue
            fila = filas.unica()
            try:
                for actor in actores:
                    actor.asignar_presion(fila.pos, unidad=self.unidad, fila=fila)
            except TypeError:
                actores.asignar_presion(fila.pos, unidad=self.unidad, fila=fila)

    def _actualizar_parapeto(self) -> None:
        """Actualiza las presiones de las bandas del parapeto.

        Los dos casos de carga se muestran a la vez: el A en la pared a
        barlovento y el B en la de sotavento. La presión responde al signo de
        la presión interna elegido.
        """
        if not self._actores_parapeto:
            return
        for pared, banda in self._actores_parapeto.items():
            for zona_parapeto, actores in banda.items():
                filas = self._parapeto.get((pared, zona_parapeto))
                if filas is None:
                    continue
                fila = filas.unica()
                presion = fila.presion(self._gcpi_actual)
                try:
                    for actor in actores:
                        actor.asignar_presion(
                            presion=presion, unidad=self.unidad, fila=fila
                        )
                except TypeError:
                    actores.asignar_presion(
                        presion=presion, unidad=self.unidad, fila=fila
                    )

    def _actualizar_titulo(self) -> None:
        """Actualiza el título de la escena."""
        texto = f"Presión {self._tipo_presion_componente_actual.value.capitalize()}"
        texto += f" ({self._textos_presion_interna[self._gcpi_actual]}GCpi)"
        if self._componente_actual_pared is not None:
            texto += f" - Componente Pared: {self._componente_actual_pared} ({self._componentes_paredes[self._componente_actual_pared]} m2)"
        if self._componente_actual_cubierta is not None:
            texto += f" - Componente Cubierta: {self._componente_actual_cubierta} ({self._componentes_cubierta[self._componente_actual_cubierta]} m2)"

        self._titulo.setear_texto(texto)
