# Investigación: RAM, kernel stock, compatibilidad y gráficos

Estado de la investigación al **2 de diciembre de 2026**. El framework y la interfaz Motorola todavía no arrancan. Esta página distingue resultados de análisis, propuestas y pruebas físicas; no contiene firmware, bibliotecas propietarias ni instrucciones de flasheo.

## Dos caminos que se pueden comparar

La línea activa usa ACK 6.6.89, con adaptación del hardware MT6779. Su base pública está fijada en el commit [`ebbf6177d5ae521e9902af2816ef56ff366bccfa`](https://android.googlesource.com/kernel/common/+/ebbf6177d5ae521e9902af2816ef56ff366bccfa/). El kernel #8 ya tuvo una ejecución física desde recovery, con observación pasiva del MT6360. Esto no demuestra un arranque de Android ni funcionamiento de microSD.

En paralelo se evaluó el kernel original **4.19.191+**. El kernel almacenado en los respaldos privados de boot y recovery coincide, y su configuración embebida coincide byte por byte con la configuración recogida del dispositivo. Conserva ION, controladores PowerVR y display de MediaTek, además de UFS. Reutilizar esa ABI podría reducir trabajo de integración con las bibliotecas del OPPO, pero todavía falta comprobar que las consume correctamente el entorno Android 14 del donante.

| Camino | Evidencia disponible | Incertidumbre principal |
| --- | --- | --- |
| ACK 6.6 | Arranque de diagnóstico y transporte I²C probados; perfil nativo pasivo de dos LDO. | Integración de alimentación, SD, gráficos y servicios Android. |
| Stock 4.19 | Kernel/configuración originales identificados; controladores originales presentes; comparación VINTF host realizada. | Ejecución de un **nuevo** entorno privado de diagnóstico con Bionic 14, USB y bibliotecas seleccionadas. |

La comparación stock propuesta usaría kernel/DT originales con un ramdisk privado nuevo. No consiste en restaurar el recovery OEM ni ejecutar su init, servicios o reglas de montaje. No se ha construido ni probado ese perfil. Un intento histórico con `fastboot boot` no acreditó ejecución del diagnóstico; no se da por disponible ese mecanismo. “RAM” describe el almacenamiento de trabajo propuesto, no garantiza cómo admite el dispositivo la imagen.

La fuente OEM pública consultada está fijada en [`235dfa346382bc864a73f37d2753cd491a072570`](https://github.com/oppo-source/android_kernel_oppo_mt6779/tree/235dfa346382bc864a73f37d2753cd491a072570). Se conserva la distinción entre esa fuente publicada y el binario F.72 del dispositivo: no se afirma equivalencia completa entre ambos. Los modos de arranque y los caminos de fallo del kernel requieren revisión propia antes de preparar una prueba; no montar datos de usuario no demuestra, por sí solo, ausencia de toda escritura autónoma del firmware.

## Sistema de prueba en RAM o por USB

El conjunto local de `system` con la adición experimental VNDK31, `system_ext` y `product` ocupa **3 157 544 960 bytes, aproximadamente 2,94 GiB**, antes de añadir una solución completa de vendor, APEX, datos temporales y memoria de ejecución. No se ha demostrado que todo quepa ni que arranque.

Una lectura en **ColorOS normal** obtuvo MemTotal de 5 746 096 KiB y MemAvailable de 3 493 632 KiB. Ese contexto también tenía swap. Esos valores **no son un presupuesto de memoria de recovery**: cambian el kernel, las reservas y los servicios activos. No se presupone que el diagnóstico disponga de esa swap.

Las configuraciones inspeccionadas de kernel #7 y stock incluyen loop, EROFS, device mapper, ext4, tmpfs, Binder y SELinux. Esto permite diseñar pruebas de montaje; no demuestra que se hayan montado esas imágenes. Los archivos EROFS guardados en tmpfs pueden coexistir con cachés descomprimidas, APEX, ART, buffers gráficos y datos efímeros. Ampliar el límite de tmpfs no crea memoria adicional. Tampoco se puede dar por válida una capa overlay con xattrs/ACL sólo por activar SELinux.

ACM y FunctionFS están integrados en las configuraciones inspeccionadas. El diagnóstico ACK ya usa USB para reportes pequeños; eso no valida un receptor de varios GiB, su integridad, caudal sostenido ni recuperación ante cortes. FunctionFS habilitado tampoco equivale a ADB funcionando. El perfil stock necesita verificar por separado UDC, rol USB y enumeración.

Antes de un Android en RAM quedan por resolver el transporte y su límite, los montajes y etiquetas, el arranque de init, APEX/VNDK31 y namespaces del linker, SELinux, servicios vendor y datos efímeros. El comportamiento real de init se contrasta con las fuentes de [montaje inicial](https://android.googlesource.com/platform/system/core/+/refs/tags/android-14.0.0_r2/init/first_stage_mount.cpp) y [SELinux](https://android.googlesource.com/platform/system/core/+/refs/tags/android-14.0.0_r2/init/selinux.cpp) de AOSP 14. El objetivo de SD nativa continúa en paralelo.

## Qué respondió VINTF

Se compiló y usó el verificador real de [libvintf AOSP 14 r2](https://android.googlesource.com/platform/system/libvintf/+/refs/tags/android-14.0.0_r2/), con metadatos HIDL/AIDL y pruebas de su biblioteca. Las comparaciones de investigación conservaron todos los requisitos y los errores; no se eliminaron HAL para producir un resultado verde.

| Comparación host | Fixture y alcance | Resultado completo |
| --- | --- | --- |
| Kernel #7, 6.6.89 | 73 XML; HAL target FCM 5, kernel target 202404 y requisitos oficiales 6.6. Configuración real con CFI/SCS activados. | Salida 65: permanecen 88 instancias HAL `unused`; sin errores de requisitos de kernel en ese fixture. |
| Stock 4.19.191+ | 72 XML; HAL/kernel target FCM 5 y configuración embebida original. | Salida 65: el mismo conjunto de 88 HAL `unused`; sin errores de requisitos de kernel en ese fixture. |

Los fixtures incluyen una declaración experimental de VNDK31 del lado framework. No equivale a que esa declaración y todas sus dependencias estén integradas en una raíz Android arrancable. El caso 6.6 usa requisitos de [`kernel/configs`, commit `1d3556b860e096874ddca674556f5d20fb3a73b0`](https://android.googlesource.com/kernel/configs/+/1d3556b860e096874ddca674556f5d20fb3a73b0/). Se preservó el release real: no se lo renombró como un GKI de otra versión. Separar el nivel de HAL del de kernel requiere respetar las [reglas VINTF](https://source.android.com/docs/core/architecture/vintf/match-rules#kernel).

`unused` es el diagnóstico concreto del checker sobre cobertura en las matrices utilizadas; no significa por sí solo que falten 88 implementaciones. Hay que reconciliar los contratos vendor/framework sin ocultar incompatibilidades. Ninguno de estos resultados es VINTF completo aprobado, VTS/CTS ni evidencia de servicios iniciados. El resultado de kernel #7 tampoco se presenta como una nueva ejecución del checker sobre kernel #8.

## Ruta gráfica pendiente

Los ELF del OPPO inspeccionados muestran una pila PowerVR/IMG con dependencias ION. El donante contiene componentes gráficos Unisoc/ARM/Mali diferentes. No se pueden intercambiar cambiando una propiedad.

El OPPO también tiene un `gralloc.default` genérico. Se preparó un cliente **Bionic ARM64** mínimo para verificar sus archivos, dependencias, símbolos y la identidad HMI. La compilación usa headers/CRT/stubs auténticos de NDK r27 con Clang del entorno de construcción; no se presenta como una ejecución de Android. El cliente tiene pruebas host y revisión independiente, pero **no se ejecutó en el teléfono**. No llama a `module.open`, asignación, lock, post ni operaciones de framebuffer. El cargador y sus dependencias sí pueden ejecutar inicializadores y destructores.

AOSP 14 conserva una adaptación [HWC2 sobre framebuffer](https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-14.0.0_r2/graphics/composer/2.1/utils/hwc2onfbadapter/HWC2OnFbAdapter.cpp). Es una pieza posible de una ruta por CPU, no un renderer. Todavía harían falta allocator/mapper/composer compatibles, RenderEngine, presentación y sincronización. La salida física observada tiene 1080×2400 píxeles y 4352 bytes por fila; el pitch debe medirse y respetarse al integrar buffers. El código [gralloc de AOSP](https://android.googlesource.com/platform/hardware/libhardware/+/refs/tags/android-14.0.0_r2/modules/gralloc/gralloc.cpp) no prueba el comportamiento del blob OEM.

No se identificó un renderer CPU utilizable en el inventario revisado. No fue una búsqueda exhaustiva del interior de todos los APK/APEX. La presencia de `gralloc.default` no demuestra SwiftShader ni ANGLE. [SwiftShader en AOSP 14](https://android.googlesource.com/platform/external/swiftshader/+/refs/tags/android-14.0.0_r2/src/Android.bp) ofrece una vía de Vulkan por CPU que todavía exigiría integración y pruebas; no se ha compilado ni ejecutado para este port. La ruta EGL/GLES y el [RenderEngine de SurfaceFlinger](https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-14.0.0_r2/libs/renderengine/RenderEngine.cpp) siguen siendo dependencias concretas.

## Pruebas que resolverían primero la incertidumbre

1. Medir memoria y validar un transporte pequeño acotado en el contexto de diagnóstico real.
2. Revisar un perfil stock separado, con modo recovery real, PID1 privado, montajes sólo de RAM y guardas de identidad/contexto. Comparar los mismos diagnósticos Bionic, toybox y BPF limitados con el control ACK; sin montar almacenamiento interno.
3. Ejecutar el cliente HMI tras revisar su integración y namespace. Un resultado correcto sólo acreditaría carga e identidad del módulo.
4. Probar por separado buffers y presentación o la ABI gráfica nativa; después SurfaceFlinger y bootanimation auténticos, y finalmente framework/SystemUI/interfaz Motorola.

Cada paso necesita evidencia nueva. Texto Linux, un PNG o un framebuffer pintado por el diagnóstico no constituyen un primer arranque gráfico de Android. El objetivo final incluye el resto del hardware y un arranque reproducible, no sólo mostrar una pantalla.
