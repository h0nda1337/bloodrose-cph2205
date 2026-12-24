# BloodRose · Búferes de aplicaciones en Android 14

> Este registro describe el laboratorio original. Las recetas que usan capturas, volúmenes, herramientas o rutas privadas requieren esos archivos locales. Para comprobar la copia pública, consulta [las instrucciones del repositorio](../../../proof/README.md).

El [resultado del compositor](GLES-31i.md) cubre la presentación de capas por HWC3. Cada aplicación puede seguir usando software antes de entregarle sus capas. El experimento de esta carpeta prepara una comprobación independiente para intercambiar imágenes con la GPU. Su resultado por sí solo no demuestra importación, dibujo de una aplicación ni una ruta sin copias.

## Diferencia entre los dos recorridos

En los volúmenes del 31o están `libEGL_angle.so`, `libGLESv2_angle.so`, `vulkan.pastel.so`, el asignador de minigbm y la implementación 4.0 de mapper. La VM 112 había registrado ANGLE 2.1.24501 y SwiftShader Vulkan 1.3 en RenderEngine. En el compositor se usan a la vez las bibliotecas privadas de EGL y Zink y `vulkan.mt6779.so` de F.72. La copia local de ColorOS contiene `gralloc.rogue.so`. Ese archivo no está instalado en el volumen de gráficos del 31o. Esta diferencia hace necesario comprobar cómo se comparten imágenes antes de modificar el renderizado de las aplicaciones.

Android usa el asignador Gralloc para crear los búferes de las ventanas con el formato y las opciones de uso que necesitan los consumidores. El cargador Vulkan de la plataforma gestiona también la comunicación de la cadena de presentación con la ventana nativa. La extensión de memoria externa de Android ofrece otro contrato para consultar e importar búferes. Conviene verificarlos por separado. Véanse [BufferQueue y Gralloc](https://source.android.com/docs/core/graphics/arch-bq-gralloc), [implementación Vulkan en Android](https://source.android.com/docs/core/graphics/implement-vulkan) y [memoria externa para AHardwareBuffer](https://docs.vulkan.org/refpages/latest/refpages/source/VK_ANDROID_external_memory_android_hardware_buffer.html).

## Comprobación acotada

El laboratorio local está en `work/bloodrose/graphics-ahb-31-01`. El archivo `br_ahb.c` define una consulta para una instancia Vulkan 1.1 o superior. Verifica la identidad de la GM9446 y del controlador F.72, enumera las extensiones de dispositivo y consulta la combinación de RGBA8, 1080 × 2400, una capa, una muestra, uso como textura y destino de color. Exige una ruta importable, conserva las opciones de uso privadas devueltas por el controlador y excluye contenido protegido.

El programa pasa las opciones devueltas por [VkAndroidHardwareBufferUsageANDROID](https://docs.vulkan.org/refpages/latest/refpages/source/VkAndroidHardwareBufferUsageANDROID.html) a [AHardwareBuffer_isSupported](https://developer.android.com/ndk/reference/group/a-hardware-buffer). También consulta una variante legible por CPU. El código no pide una imagen del usuario ni llama a las funciones de asignación, bloqueo o importación de memoria externa. No modifica las extensiones de la instancia ni los formatos de pantalla.

## Control en VM

Desde WSL, con el usuario de compilación, ejecutar `python3 -B run_vm.py ahb-02` en la carpeta del laboratorio. El nombre debe estar libre para conservar los ensayos anteriores. El control `ahb-01` usa el kernel 31, QEMU ARM64 sin red ni GPU y el entorno de enlace de `dyn-10`. El enlazador de Android resuelve la función de `libnativewindow.so`. El ejecutable de pruebas sustituye los proveedores de información con funciones simuladas. Los 32 casos pasaron, incluidos la identidad equivocada, los informes incompletos, la ausencia de extensión, las dimensiones insuficientes, la necesidad de una asignación dedicada y el rechazo del asignador.

La huella SHA-256 del recibo de `ahb-01` es `c53ba4db24445f311f438dd505420936326ba0d975d1246946e9eedac7ad3e4a`. No se incorpora el ejecutable de pruebas ni sus respuestas simuladas al paquete del teléfono.

## Lectura del diagnóstico en el 31p

El mensaje `BRINPUT/6` mantiene las marcas de actividad y capa y los contadores de presentaciones reales del 31n. En lugar de las dos medidas parciales de costo entrega seis bits para la consulta. La media total del compositor se conserva. Si el informe de la consulta y el contador de presentación difieren en más de 16 cuadros, se considera que no hay medición.

| Estado | Qué indica |
|---|---|
| `unavailable` | Falta un informe sincronizado. |
| `invalid_input`, `wrong_hardware`, `api_version` | No se cumplió una condición inicial de la consulta. |
| `extension_query`, `extension_missing` | No se pudo enumerar el soporte o falta la extensión necesaria. |
| `format_unsupported`, `not_importable` | Falló la consulta del formato o no se anunció memoria importable de ese tipo. |
| `dimensions`, `usage` | El tamaño, las muestras u opciones de uso no son aptos para la prueba. |
| `allocator_rejected` | El asignador rechazó el descriptor solicitado. |
| `descriptor_supported` | El controlador y el asignador declararon viabilidad para ese descriptor. Sólo entonces se informan los indicadores de asignación dedicada y lectura opcional por CPU. |

Para demostrar intercambio real aún hay que asignar un búfer sintético desechable, consultar sus propiedades de memoria, importarlo en una imagen compatible, sincronizar productor y consumidor y validar un patrón conocido. Una prueba posterior debe identificar por separado el renderizador del proceso de la aplicación y comprobar varias presentaciones correctas en una ventana. Hasta entonces se conserva el renderizador de las aplicaciones.

## Resultado del 31p en el Oppo

El usuario percibió una fluidez parecida a la prueba anterior. Las muestras del asistente incluyeron actividad y capa en ambos cortes. El contador de HWC3 aumentó de 64 a 114, **50 presentaciones nuevas por GLES**. El costo medio acumulado quedó entre 96 y menos de 104 ms en ambos cortes. No es una medida de FPS. El lector entregó 6 pulsaciones y 6 liberaciones en 51 paquetes sin descartes. El FT3518 registró un error de protocolo sin parada. No se detectó un inicio repetido de Android en esta ventana. Esta prueba no recorre la transición final al escritorio.

El compositor conservó `not_importable` en ambos cortes. Es una única consulta y se lee dos veces. La extensión estaba anunciada y la función de consulta devolvió éxito para RGBA8 como textura y destino de color. El código 7 agrupa dos posibilidades, ausencia del indicador de importación o ausencia del tipo AHB en la máscara compatible. El resultado no distingue entre ellas en BloodRose. El programa salió **antes** de consultar el asignador. No hubo importación ni lectura de un búfer externo. Este ensayo siguió usando el transporte de píxeles del 31o.

- Sesión en `work/bloodrose/physical-kernel31-glesp-20261224T030119Z`. La única escritura de partición fue recovery. El usuario reinició y se verificó ColorOS F.72 en arranque normal al 99 %. No se restauró ni releyó recovery.
- El SHA-256 de `verification.json` de la sesión es `fa083cb0db6d90e8f181e7bced5bbb415e6eca2b48ab67c98762104504706ac9`. El del inventario de la imagen gráfica de 31p es `3e0a36c091709f592f7d3f6b47e441d46fe58500cf341e4c0a49eecf62c48627`.

## Comparación con ColorOS F.72

Se ejecutó un programa ARM64 temporal, sin privilegios, con la biblioteca pública `libvulkan.so`. Se verificó su retirada con el directorio de prueba y el regreso de la comprobación de modelo, versión y arranque. El ensayo solamente consultó propiedades de la GPU física, sin dispositivo lógico, ventanas ni imágenes de usuario. Informó Vulkan 1.1.131 y revisión 3 de la extensión AHB.

Cada uno de los tres formatos (RGBA8 lineal, RGBA8 sRGB y RGB565) se probó con cuatro usos (muestreo, destino de color, ambos, y ambos con transferencia en las dos direcciones). Cada pareja se consultó con cuatro cadenas de propiedades y el modo de almacenamiento `VK_IMAGE_TILING_OPTIMAL`.

| Cadena | Consultas correctas | Indicadores de memoria | Máscara incluye AHB | Uso de Android devuelto |
|---|---:|---|---|---|
| Formato básico sin memoria externa | 12/12 | No solicitado | No solicitado | No solicitado |
| Externa | 12/12 | 7 | 0/12 | No solicitado |
| Externa seguida de uso AHB | 12/12 | 7 | 0/12 | Muestreo y destino, 12/12 |
| Uso AHB seguido de externa | 12/12 | 7 | 0/12 | Muestreo y destino, 12/12 |

En los 36 casos externos se anunciaron memoria dedicada, exportación e importación. En ninguno apareció el tipo de identificador de AHB en la máscara compatible. Se midió sólo la pertenencia de ese tipo, no el resto de la máscara. Las 48 respuestas permiten las dimensiones y una muestra. Las 24 respuestas con información de uso incluyeron ambos usos sin solicitar protección. Este control comprueba dimensiones, capas y muestras. El límite de bytes del recurso se comprueba por separado en 31p si pasa la validación de compatibilidad.

La [definición de las propiedades de memoria externa de Khronos](https://docs.vulkan.org/refpages/latest/refpages/source/VkExternalMemoryProperties.html) exige que la máscara incluya el tipo consultado. Hay por tanto una respuesta inconsistente en la ruta de ColorOS. La ruta directa del HAL en BloodRose aún no aporta ese desglose. El control apunta al campo de compatibilidad y desaconseja repetir sólo cambios de uso. Se conserva la validación. No se puede extrapolar esta anomalía a toda la [integración de Vulkan y ventanas de Android](https://source.android.com/docs/core/graphics/implement-vulkan) ni atribuirle los tirones.

Los archivos privados del control están en `work/bloodrose/graphics-ahb-formats-31`. El ejecutable se compiló con Clang de NDK r27d para API 31. El programa de host valida el dispositivo antes y después y sólo guarda filas numéricas, identificadores públicos del modelo gráfico y huellas. Desde esta carpeta, `python -B verificar_ahb.py` coteja archivos y resultados sin conexión al teléfono. El verificador principal `python -B verificar.py` contrasta los ensayos de recovery con sus comprobantes.
