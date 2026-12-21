# BloodRose · Motorola Android 14 en el OPPO Reno5 Lite

**El OPPO Reno5 Lite CPH2205 ya muestra el asistente de Motorola y responde al tacto.** El sistema del Moto G04 (`lion`) se ejecuta desde cinco volúmenes en RAM. El kernel experimental de BloodRose arranca por `recovery` y ColorOS F.72 conserva su ruta de arranque normal.

Esta versión de laboratorio llega a la configuración inicial. Aún falta confirmar que Android completa la configuración y muestra un escritorio estable. La interfaz funciona con renderizado por software. No hay una ROM instalable para uso diario.

[Resultados en el teléfono](docs/phone-2026-12-21.md) · [Kernel #31](kernel/profiles/cph2205-31/) · [PowerVR](docs/powervr-2026-12-21.md) · [Roadmap](docs/roadmap.md)

## Estado al 21 de diciembre de 2026

| Área | Última evidencia | Pendiente |
| --- | --- | --- |
| Pantalla | El panel muestra la animación naranja a 1080 × 2400. El traspaso al compositor deja el logo limpio. | Reducir los tirones y medir la presentación de fotogramas. |
| Android | La bienvenida de Motorola apareció con #25. El perfil #31g montó cinco volúmenes y reservó hasta 768 MiB para datos temporales. | Almacenamiento persistente y arranque hasta HOME. |
| Táctil | El FocalTech FT3518 permitió abrir, desplazar, cerrar y volver a abrir el selector de idiomas con #31c. | Pruebas prolongadas y revisión de los errores de lectura registrados. |
| Asistente | En #31g se ven el texto y el dibujo de la SIM. La pantalla siguiente se lee al pulsar «Omitir». | Contraste en navegación y correo, retorno al inicio y pantalla negra al finalizar. |
| GPU | El kernel #31 leyó dos veces el identificador PowerVR `24.50.208.504`. La prueba devolvió los dominios de energía a su estado previo. | Inicio del firmware, renderizado Vulkan en el chip y aceleración de Android. |
| ColorOS | Las diez sesiones de configuración y los seis diagnósticos de GPU publicados tienen comprobación posterior de arranque normal en F.72. | Mantener esta comprobación independiente de los resultados del port. |

## Qué contiene esta entrega

- [Fuentes y configuración de #31](kernel/profiles/cph2205-31/) sobre Android Common Kernel 6.6.89 para MT6779. [El perfil histórico #8](kernel/README.md) conserva su serie original.
- [Código de laboratorio](diagnostics/bringup-2026-12-21/) para el compositor, el reproductor, la entrega de eventos, la paleta, los diagnósticos de GPU y las pruebas de RAM.
- [Registro de pruebas](proof/verified-milestones-2026-12-21.json) con resultados por perfil, tiempos, recuentos agregados y huellas de las compilaciones.
- [Política de pruebas](docs/testing-policy.md) y [procedencia](NOTICE.md). Los informes históricos del [2](docs/progress.md), [4](docs/android-bringup-2026-12-04.md) y [5 de diciembre](docs/recovery-bootanimation-2026-12-05.md) describen el estado de esas fechas.

## Uso del repositorio

El [manifiesto de publicación](PUBLICATION-MANIFEST.json) enumera los archivos públicos y sus hashes. Las recetas de laboratorio dependen de una copia local compatible del firmware, de los datos del dispositivo de prueba y de herramientas externas. El repositorio excluye los paquetes para el teléfono, los archivos de identidad y las imágenes de los fabricantes.

La prueba de Android con #31g usa una sesión manual después de la carga. Los diagnósticos de GPU tienen un flujo independiente y pueden fallar antes de entregar un informe. Dos ensayos de PowerVR terminaron con un fallo de kernel. Consulta los [límites del ensayo](docs/powervr-2026-12-21.md) antes de interpretar sus resultados.

## Licencias y material excluido

Se conservan los avisos originales y las licencias por archivo. El código derivado del kernel mantiene GPL-2.0 y las excepciones aplicables. Las herramientas propias usan la licencia indicada en su fuente. Consulta [`LICENSE`](LICENSE), [`NOTICE.md`](NOTICE.md) y [`LICENSES/`](LICENSES/).

No se incluyen contraseñas, tokens, claves, seriales, IMEI, direcciones privadas, datos de usuario, conversaciones, logs crudos, volcados, firmware de fabricantes, imágenes originales, DTB/DTBO del dispositivo ni bibliotecas propietarias. Los hashes y resúmenes técnicos permiten registrar resultados sin distribuir esos archivos.

Proyecto independiente, sin afiliación con OPPO, Motorola o Google. Los nombres de productos identifican las plataformas estudiadas.
