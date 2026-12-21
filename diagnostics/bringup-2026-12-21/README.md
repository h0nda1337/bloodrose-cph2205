# Fuentes de laboratorio de BloodRose

Esta entrega reúne el trabajo posterior a la [serie del 5 de diciembre](../bringup-2026-12-05/). La numeración de las carpetas identifica experimentos. Incluye variantes descartadas para poder interpretar los resultados y comparar enfoques.

## Guía de lectura

| Tema | Fuentes y pruebas |
| --- | --- |
| Arranque en RAM | [Capacidad y presupuesto de memoria](physical-ui-capacity-01/), [receptor de volúmenes](recovery-volume-bundle-01/), [supervisión de la sesión manual](physical-ui-manual-31d/) |
| Presentación del logo | [Ajuste a pantalla completa](ranchu-bootanimation-cover-17088453-01/), [procesamiento vectorial](ranchu-cover-vector-01/), [recuperación de búferes](bootanimation-callback-abi-01/), [reproductor paralelo](bootanimation-cpu-pipeline-01/) |
| Tiempos | [Cadencia](drm-cadence-01/), [duración de las fases](drm-phase-cost-01/), [medición por fotograma](drm-movie-probe-01/), [actividad de CPU](drm-cpu-probe-01/) |
| Táctil | [Controlador y bus simulado](kernel-reference/cph2205-ft3518-touch-08/), [preparación del árbol](kernel-reference/cph2205-ft3518-touch-dt-04/), [lectura de eventos](physical-ui-route-31c/), [compatibilidad de ventanas](window-route-abi-01/) |
| Interfaz | [Paleta](ui-setup-palette-01/), [contraste](ui-setup-contrast-02/), [pantalla de SIM](ui-setup-sim-03/), [relleno y opacidad](ranchu-ui-opacity-02/), [perfil #31g](physical-ui-sim-31g/) |
| Servicios | [Brillo](brightness-donor-rro-01/), [audio en VM](vm-audio-hal-01/), [almacenamiento de prueba](vm-storage-config-01/), [batería](kernel-reference/cph2205-mt6359-batadc-01/) |
| GPU | [Lectura, identificación y controlador](kernel-reference/mt6779-powervr-31/) |

Los directorios `physical-ui-*` son material de análisis, construcción y supervisión de ensayos previos. Los archivos identificados como `physical-binary/GuestFrameComposer.cpp` y `device-01/surface.cpp` son fuentes en texto. Los nombres conservan el contexto del laboratorio. Los archivos con firmas de fotogramas incluyen metadatos y hashes. No se incluyen fotogramas del fabricante.

## Dependencias y límites

Los scripts individuales dependen de insumos externos, de versiones concretas del árbol AOSP y de la disposición privada del laboratorio. Se omiten imágenes, datos de placa y de identidad, lanzadores ligados al dispositivo, registros completos, claves, bloques de datos y traducciones procedentes del firmware. Varias pruebas de integración requieren esos insumos. La copia pública no ejecuta el port por sí sola.

Los recursos propios de la SIM están en [res](ui-setup-sim-03/res/). El [generador](ui-setup-sim-03/build_sim.py) lee las cadenas de una copia compatible del firmware del usuario. El objetivo del asistente de generación local figura en el [roadmap](../../docs/roadmap.md).

[Pruebas físicas y resultados pendientes](../../docs/phone-2026-12-21.md) · [Comprobantes](../../proof/verified-milestones-2026-12-21.json) · [Perfil de kernel](../../kernel/profiles/cph2205-31/)
