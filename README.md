# BloodRose · Motorola Android 14 en el OPPO Reno5 Lite

**El OPPO Reno5 Lite CPH2205 ya muestra el asistente de Motorola y responde al tacto.** El sistema del Moto G04 (`lion`) se ejecuta desde cinco volúmenes en RAM. El kernel experimental de BloodRose arranca por `recovery` y ColorOS F.72 conserva su ruta de arranque normal.

**La PowerVR Rogue GM9446 ya compone capas del asistente de Android.** El perfil #31q utiliza EGL 1.5 y OpenGL ES 2.0 con Mesa Zink sobre Vulkan de ColorOS F.72. El asistente estuvo activo y visible en las dos mediciones y el contador avanzó de 73 a 128 presentaciones. Al mover el indicador táctil y desplazar la lista de idiomas, la imagen se mantuvo limpia y la fluidez fue similar a la del ensayo anterior.

Las aplicaciones aún dibujan por software. Persisten tirones y se han observado vueltas a la bienvenida y una pantalla negra al terminar la configuración. El proyecto sigue en fase de laboratorio, con datos temporales y sin una ROM de uso diario.

[Informe de la GPU](docs/laboratorio/GPU-kernel31/AVANCE.md) · [Compositor](docs/laboratorio/GPU-kernel31/GLES-31i.md) · [Fuentes del 24 de diciembre](diagnostics/bringup-2026-12-24/) · [Kernel #31](kernel/profiles/cph2205-31/) · [Roadmap](docs/roadmap.md)

## Estado al 24 de diciembre de 2026

| Área | Última evidencia | Pendiente |
| --- | --- | --- |
| Pantalla | El panel muestra la animación naranja a 1080 × 2400. El traspaso al compositor deja el logo limpio. | Reducir los tirones y medir la presentación de fotogramas. |
| Android | La bienvenida de Motorola apareció con #25. El perfil #31g montó cinco volúmenes y reservó hasta 768 MiB para datos temporales. | Almacenamiento persistente y arranque hasta HOME. |
| Táctil | El FocalTech FT3518 permitió abrir, desplazar, cerrar y volver a abrir el selector de idiomas con #31c. | Pruebas prolongadas y revisión de los errores de lectura registrados. |
| Asistente | En #31g se ven el texto y el dibujo de la SIM. La pantalla siguiente se lee al pulsar «Omitir». | Contraste en navegación y correo, retorno al inicio y pantalla negra al finalizar. |
| PowerVR | El firmware arrancó. Los controles Vulkan y GLES verificaron 24 576 y 16 384 píxeles, respectivamente. | Comprobar los búferes compartidos y la ruta de las aplicaciones. |
| Composición | Cuatro ensayos con el asistente visible confirmaron actividad de HWC3 y GLES. En #31q se evitó copiar entre el 32 % y menos del 34 % de las filas de la última etapa. | Reducir el costo del compositor. La media acumulada final de #31q estuvo entre 80 y menos de 88 ms. |
| ColorOS | Se verificó el regreso al arranque normal de F.72 después de #31q. La única partición escrita fue recovery. | Conservar la comprobación del arranque normal en cada sesión. |

## Qué contiene esta entrega

- [Fuentes del DDK y del compositor](diagnostics/bringup-2026-12-24/) con las pruebas de comparación de píxeles y el historial. El [borrador #31r](diagnostics/bringup-2026-12-24/experimental/) está separado y sin compilar.
- [Evidencia de 12 diagnósticos de GPU y 9 ensayos de Android](docs/laboratorio/GPU-kernel31/verification.json) y [control de formatos en ColorOS](proof/gm9446-formats-2026-12-24.json).
- [Fuentes y configuración de #31](kernel/profiles/cph2205-31/) sobre Android Common Kernel 6.6.89 para MT6779. [El perfil histórico #8](kernel/README.md) conserva su serie original.
- [Código de laboratorio](diagnostics/bringup-2026-12-21/) para el compositor, el reproductor, la entrega de eventos, la paleta, los diagnósticos de GPU y las pruebas de RAM.
- [Registro de pruebas](proof/verified-milestones-2026-12-21.json) con resultados por perfil, tiempos, recuentos agregados y huellas de las compilaciones.
- [Política de pruebas](docs/testing-policy.md) y [procedencia](NOTICE.md). Los informes históricos del [2](docs/progress.md), [4](docs/android-bringup-2026-12-04.md) y [5 de diciembre](docs/recovery-bootanimation-2026-12-05.md) describen el estado de esas fechas.

## Uso del repositorio

El [manifiesto de publicación](PUBLICATION-MANIFEST.json) enumera los archivos públicos y sus hashes. Las recetas de laboratorio dependen de una copia local compatible del firmware, de los datos del dispositivo de prueba y de herramientas externas. El repositorio excluye los paquetes para el teléfono, los archivos de identidad y las imágenes de los fabricantes.

La prueba de Android con #31q usa una sesión manual después de la carga. Los diagnósticos de GPU tienen un flujo independiente y pueden fallar antes de entregar un informe. Los primeros fallos están en el [informe del 21 de diciembre](docs/powervr-2026-12-21.md). Para comprobar los archivos de esta publicación sin teléfono, ejecuta `python3 -B tools/verify_publication.py` desde la raíz del repositorio.

## Licencias y material excluido

Se conservan los avisos originales y las licencias por archivo. El código derivado del kernel mantiene GPL-2.0 y las excepciones aplicables. Las herramientas propias usan la licencia indicada en su fuente. Consulta [`LICENSE`](LICENSE), [`NOTICE.md`](NOTICE.md) y [`LICENSES/`](LICENSES/).

No se incluyen contraseñas, tokens, claves, seriales, IMEI, direcciones privadas, datos de usuario, conversaciones, logs crudos, volcados, firmware de fabricantes, imágenes originales, DTB/DTBO del dispositivo ni bibliotecas propietarias. Los hashes y resúmenes técnicos permiten registrar resultados sin distribuir esos archivos.

Proyecto independiente, sin afiliación con OPPO, Motorola o Google. Los nombres de productos identifican las plataformas estudiadas.
