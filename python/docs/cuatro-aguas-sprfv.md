# Cuatro aguas: revisión del SPRFV

## Criterio de cálculo

La Tabla 2.2-1 y la Figura 2.4-1 del CIRSOC 102-2025 incluyen cuatro aguas.
La dirección se mide respecto de la cumbrera global; no se redefine por la
normal de cada cara. Se materializan los campos de la figura sobre los cuatro
faldones reales:

| Viento | Campo en planta |
| --- | --- |
| Paralelo, cualquier pendiente | Bandas desde el borde de barlovento, longitud global L |
| Normal, pendiente < 10° | Bandas desde barlovento, L igual al ancho |
| Normal, pendiente ≥ 10° | Semiplantas a barlovento y sotavento de la proyección de la cumbrera |

La última fila recorta también los triángulos de ambos extremos. Es la
materialización geométrica adoptada para la figura; no supone que CIRSOC
publique una tabla independiente para esos triángulos. Cada presión actúa
normal al plano físico de su polígono.

Se conservan dos campos exteriores completos: valores tabulados y alternativa
-0,18 en bandas, o los dos valores de barlovento con sotavento fijo. Cada campo
se combina separadamente con ambos signos de GCpi. No hay un tercer campo
lateral ni selección de máximos por cara.

La reducción por área del valor -1,3 es opcional en la figura. Se adopta factor
1: no se usa el área rectangular de dos aguas para reducirlo en cuatro aguas.
El comportamiento de las demás tipologías permanece sin cambios.

## Fuentes y alcance

- [INTI, CIRSOC 102-2025](https://icomunicacion.inti.gob.ar/2025/cirsoc/Reglamento-CIRSOC-102-25.pdf):
  Tabla 2.2-1 (página impresa 76), Figura 2.4-1 (86–87), Art. 2.4.1.
- [ASCE, consulta sobre el extremo triangular con viento paralelo](https://collaborate.asce.org/standards-exchange/question/mwfrs-wind-pressures-on-hipped-end-wind-parallel-to-ridge):
  cierre del consultante del 06/11/2023, que comunica la respuesta recibida del
  subcomité de viento. Es un antecedente aclaratorio publicado por el consultante,
  no una interpretación formal de CIRSOC.
- [Investigación publicada por ASCE](https://ascelibrary.org/doi/10.1061/JSENDH.STENG-14983):
  corrobora el tratamiento longitudinal mediante patrones de dos aguas. No se
  incorporan sus coeficientes propuestos ni se sustituye la edición argentina.

Este módulo produce presiones para dos direcciones de referencia, con sentidos
inversos obtenibles por reflexión. No genera las combinaciones globales y
torsionales de la Figura 2.4-8 ni verifica el edificio completo. Se mantienen
las restricciones geométricas documentadas y el aviso de mínimos del reporte.

## Comprobaciones reproducibles

Los casos son sintéticos, ajenos a una obra. `tests/test_cuatro_aguas.py` verifica:

- Pendiente 30°, h/L normal = 0,5: Cp de barlovento -0,2 y +0,2; sotavento -0,6.
- Viento paralelo, h/L ≤ 0,5: bandas -0,9, -0,9, -0,5, -0,3 y alternativa
  uniforme -0,18. Los triángulos no reciben coeficientes normales.
- h/L = 1: se conserva -1,3 aun con área grande; no actúa una reducción implícita.
- En 20 × 40 m, cada semiplanta normal ocupa 400 m². Para pendiente 30°,
  la proyección horizontal de cada trapecio longitudinal es 300 m².
  Integrando fuerzas sobre las caras reales se obtiene, para cada campo y GCpi:
  Fy = -(pw + ps) × 400; Fx = (ps - pw) × tan(30°) × 300; Fz = 0.
  Esta comprobación no reutiliza el recortador para obtener las áreas de referencia.
- Cobertura total sin superficies omitidas, normales hacia afuera y asignación de
  cada actor exclusivamente a su campo activo, en plantas rectangulares y cuadradas.

Se verifica p = qh × (G × Cp - GCpi) y su alternativa de presión interna, sin
sumar ambos estados. Para cerramiento distinto se conservan las reglas existentes
de qi; estas igualdades de prueba corresponden al caso cerrado sintético.

## Corrección de la propuesta inicial

Se retiró la reclasificación local de los extremos con viento paralelo y las
bandas laterales independientes con viento normal. También se retiró la
reducción por área heredada. Las pruebas antiguas que fijaban esos supuestos
se sustituyeron por referencias de la tabla y por integración independiente.
