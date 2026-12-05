# BloodRose — Motorola Android 14 para OPPO Reno5 Lite

BloodRose es un port experimental del sistema Motorola Android 14 del Moto G04 (`lion`) al **OPPO Reno5 Lite CPH2205 / MediaTek MT6779**. El trabajo incluye adaptación del kernel, controladores, integración de vendor/HAL y arranque del sistema Android.

**Estado: port experimental. La animación de Motorola ya se verificó en dos VMs ARM64, una con el kernel de recovery #14. La presentación en el Oppo y la interfaz de Android siguen pendientes.** Aquí se publican fuentes, parches, configuraciones y resultados comprobados.

## Qué kernel usamos

Las pruebas actuales emplean una adaptación de **Android Common Kernel 6.6.89** para el hardware del Oppo. El kernel #11 arrancó físicamente en recovery. El #12 añade firmas integradas de fs-verity. El #14 inicia Motorola con volúmenes en RAM en la VM y su primer ensayo físico se detuvo antes de activar USB.

El arranque normal de ColorOS conserva su kernel original **4.19.191+**. Las pruebas del port se realizan desde recovery. También se investiga una comparación aislada con el kernel stock para evaluar la compatibilidad de sus controladores; esa alternativa todavía no tiene una prueba gráfica.

## Progreso verificado · 5 de diciembre de 2026

| Componente | Evidencia y límite |
| --- | --- |
| Pantalla y buffers | Se confirmó un patrón físico de simpledrm/KMS y el intercambio DMA-BUF. En la VM, EGL por software y simpledrm mostraron tres fotogramas de Motorola con la paleta BloodRose a 1080 × 2400. Quedan la prueba física de la animación y la aceleración PowerVR. |
| I²C0 del táctil | El controlador nativo enlazó en recovery y apareció `i2c-0`. La prueba se completó con ambos clientes deshabilitados. Falta leer tramas físicas del FocalTech. |
| ART y framework | El firmware activó 36 APEX y ejecutó un DEX de prueba en la VM con SELinux enforcing. Después, zygote precargó 17.306 clases y SystemServer llegó al arranque de Activity Manager. En el ensayo gráfico más reciente, SystemServer falla con una tabla vacía de brillo de pantalla. |
| fs-verity y HIDL | La traza del kernel #12 confirmó la restricción del keyring con retorno 0. El daemon Motorola `hwservicemanager` consiguió registrar su contexto Binder en la VM. La firma de `odsign`, los HAL y el arranque completo siguen pendientes. |
| Regreso a ColorOS | ColorOS F.72 arrancó normalmente tras la prueba física de I²C0. Después del primer intento de #14, el usuario confirmó el regreso a ColorOS mediante un reinicio forzado. La escritura se limitó a recovery. |
| MicroSD y subsistemas restantes | MMC02 tiene 226 casos host y un objeto ARM64 compilado. Su integración física, audio, conectividad, cámaras, sensores y gestión de energía siguen pendientes. |

El objetivo sigue siendo un arranque reproducible hasta la interfaz Motorola y la validación real de todo el hardware. BloodRose es independiente del proyecto BlueRose / One UI.

## Contenido

- [`kernel/`](kernel/): base ACK fijada, serie de parches y configuración del kernel probado; candidatos separados de lo ya ensayado.
- [`diagnostics/`](diagnostics/): fuentes de diagnóstico, dependencias de código y pruebas sintéticas.
- [`tools/`](tools/): herramientas de preparación y análisis con configuración local de identidad obligatoria.
- [`docs/kernel-source.md`](docs/kernel-source.md): procedencia y reconstrucción del árbol del kernel.
- [`docs/progress.md`](docs/progress.md): hitos, límites y fallos corregidos.
- [Arranque de Android en la VM](docs/android-bringup-2026-12-04.md) y [gráficos y táctil en el Oppo](docs/graphics-touch-2026-12-04.md).
- [`docs/testing-policy.md`](docs/testing-policy.md): aislamiento de pruebas y preservación de ColorOS.
- [`docs/roadmap.md`](docs/roadmap.md): trabajo pendiente.
- [`proof/verified-milestones.json`](proof/verified-milestones.json): resumen público estructurado, sin logs ni identificadores privados.
- [Animación de Motorola y primer ensayo de recovery #14](docs/recovery-bootanimation-2026-12-05.md), [comprobantes](proof/verified-milestones-2026-12-05.json) y [fuentes de laboratorio](diagnostics/bringup-2026-12-05/).
- [Evidencia del 4 de diciembre](proof/verified-milestones-2026-12-04.json) y [fuentes de laboratorio](diagnostics/bringup-2026-12-04/).

La base upstream se obtiene de [Android Common Kernel](https://android.googlesource.com/kernel/common/), commit `ebbf6177d5ae521e9902af2816ef56ff366bccfa`. El árbol de fuentes del kernel #8 es `f4b2e0e4e29b0c72a58e8dc1910190c12a354ca9`. La configuración y el orden exacto de aplicación están documentados en el directorio del kernel.

## Uso de las herramientas

Empieza por la documentación de cada componente. Clonar este repositorio no prepara una imagen lista para flashear. Los datos del dispositivo, las imágenes originales y las bibliotecas propietarias deben permanecer en almacenamiento local privado.

Las variantes públicas de diagnóstico requieren configurar la identidad del teléfono; no contienen el serial del equipo de desarrollo. Los cambios de configuración para publicación no se presentan como los mismos binarios ligados a identidad que se ejecutaron en las pruebas históricas.

## Licencias y material excluido

Se conservan los avisos originales y las licencias por archivo. El código derivado del kernel mantiene GPL-2.0 y las excepciones aplicables; las herramientas propias usan la licencia indicada en su fuente. Consulta [`LICENSE`](LICENSE), [`NOTICE.md`](NOTICE.md) y [`LICENSES/`](LICENSES/).

No se incluyen contraseñas, tokens, claves, seriales, IMEI, direcciones privadas, datos de usuario, conversaciones, logs crudos, volcados, firmware de fabricantes, imágenes originales, DTB/DTBO del dispositivo ni bibliotecas propietarias. Los hashes y resúmenes técnicos permiten registrar resultados sin distribuir esos archivos.

Proyecto independiente, sin afiliación con OPPO, Motorola o Google. Los nombres de productos identifican las plataformas estudiadas.
