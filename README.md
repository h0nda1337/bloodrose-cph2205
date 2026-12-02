# BloodRose — Motorola Android 14 para OPPO Reno5 Lite

BloodRose es un port experimental del sistema Motorola Android 14 del Moto G04 (`lion`) al **OPPO Reno5 Lite CPH2205 / MediaTek MT6779**. El trabajo incluye adaptación del kernel, controladores, integración de vendor/HAL y arranque del sistema Android.

**Estado: desarrollo inicial de hardware. La interfaz de Android todavía no arranca y no hay una ROM funcional para instalar.** Este repositorio publica fuentes, parches, configuraciones, herramientas y resultados comprobados; no distribuye firmware Motorola/OPPO ni respaldos de un teléfono.

## Qué kernel usamos

Las pruebas actuales emplean una adaptación de **Android Common Kernel 6.6.89**, compilada para el hardware del OPPO. No usamos el kernel del firmware Motorola ni presentamos el kernel como escrito desde cero.

El arranque normal de ColorOS conserva su kernel original **4.19.191+**. Las pruebas del port se realizan desde recovery. También se investiga una comparación aislada con el kernel stock para evaluar la compatibilidad de sus controladores; esa alternativa todavía no tiene una prueba gráfica.

## Progreso verificado — 2 de diciembre de 2026

| Componente | Evidencia y límite |
| --- | --- |
| Kernel experimental #8 | Compilado con Clang/LLD 19.1.7 y arrancado físicamente desde recovery. Tres capturas de **una ejecución** verifican su identificación. |
| I²C MT6779 | Transporte y reloj adaptados; lectura de identidad del PMIC y lecturas CRC verificadas. |
| MT6360 | Perfil nativo pasivo con **dos proveedores, LDO3 y LDO5**. Cinco lecturas del probe; el lector de diagnóstico sólo consulta caché/sysfs. |
| Alimentación | No se activan raíles ni IRQ del MT6360 en este perfil. Los valores nominales almacenados no son voltajes eléctricos medidos. |
| CFI / Shadow Call Stack | Activados en la configuración y comprobados en comandos de compilación. No equivale a una auditoría completa de protección en ejecución. |
| Regreso a ColorOS | Arranque normal de ColorOS F.72 / Android 13 comprobado después del ensayo. Recovery experimental permanece instalado. |
| MicroSD | Candidato MMC02 con 226 casos host y objeto ARM64 compilado. **No integrado ni probado con una tarjeta**; MMC permanece deshabilitado en el kernel #8. |
| Bibliotecas Android | Diagnósticos anteriores ejecutaron linker, toybox y una prueba BPF limitada del sistema Motorola. Eso no constituye un arranque de Android. |
| Gráficos | Integración Android/GPU pendiente. Cliente de identificación gralloc preparado y revisado offline; aún no ejecutado en Android. |
| Pantalla/táctil/audio/radio/cámaras/sensores | Validación del sistema portado pendiente. Ver texto Linux en pantalla no es una interfaz Android. |

El objetivo sigue siendo un arranque reproducible hasta la interfaz Motorola y la validación real de todo el hardware. BloodRose es independiente del proyecto BlueRose / One UI.

## Contenido

- [`kernel/`](kernel/): base ACK fijada, serie de parches y configuración del kernel probado; candidatos separados de lo ya ensayado.
- [`diagnostics/`](diagnostics/): fuentes de diagnóstico, dependencias de código y pruebas sintéticas.
- [`tools/`](tools/): herramientas de preparación y análisis con configuración local de identidad obligatoria.
- [`docs/kernel-source.md`](docs/kernel-source.md): procedencia y reconstrucción del árbol del kernel.
- [`docs/progress.md`](docs/progress.md): hitos, límites y fallos corregidos.
- [`docs/testing-policy.md`](docs/testing-policy.md): aislamiento de pruebas y preservación de ColorOS.
- [`docs/roadmap.md`](docs/roadmap.md): trabajo pendiente.
- [`proof/verified-milestones.json`](proof/verified-milestones.json): resumen público estructurado, sin logs ni identificadores privados.

La base upstream se obtiene de [Android Common Kernel](https://android.googlesource.com/kernel/common/), commit `ebbf6177d5ae521e9902af2816ef56ff366bccfa`. El árbol de fuentes del kernel #8 es `f4b2e0e4e29b0c72a58e8dc1910190c12a354ca9`. La configuración y el orden exacto de aplicación están documentados en el directorio del kernel.

## Uso de las herramientas

Empieza por la documentación de cada componente. Clonar este repositorio no prepara una imagen lista para flashear. Los datos del dispositivo, las imágenes originales y las bibliotecas propietarias deben permanecer en almacenamiento local privado.

Las variantes públicas de diagnóstico requieren configurar la identidad del teléfono; no contienen el serial del equipo de desarrollo. Los cambios de configuración para publicación no se presentan como los mismos binarios ligados a identidad que se ejecutaron en las pruebas históricas.

## Licencias y material excluido

Se conservan los avisos originales y las licencias por archivo. El código derivado del kernel mantiene GPL-2.0 y las excepciones aplicables; las herramientas propias usan la licencia indicada en su fuente. Consulta [`LICENSE`](LICENSE), [`NOTICE.md`](NOTICE.md) y [`LICENSES/`](LICENSES/).

No se incluyen contraseñas, tokens, claves, seriales, IMEI, direcciones privadas, datos de usuario, conversaciones, logs crudos, volcados, firmware de fabricantes, imágenes originales, DTB/DTBO del dispositivo ni bibliotecas propietarias. Los hashes y resúmenes técnicos permiten registrar resultados sin distribuir esos archivos.

Proyecto independiente, sin afiliación con OPPO, Motorola o Google. Los nombres de productos identifican las plataformas estudiadas.
