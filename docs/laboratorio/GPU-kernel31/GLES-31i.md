# BloodRose · Composición de Android con EGL y OpenGL ES

> Este registro describe el laboratorio original. Las recetas que usan capturas, volúmenes, herramientas o rutas privadas requieren esos archivos locales. Para comprobar la copia pública, consulta [las instrucciones del repositorio](../../../proof/README.md).

## Qué hace el candidato 31i

El candidato conserva el kernel de recuperación 6.6.89 #31, el controlador de pantalla simpledrm, el FT3518, el asistente y la paleta de 31g. Carga en RAM el módulo firmado de la [prueba de EGL](EGL-22.md) y el firmware PowerVR F.72. Verifica tamaños, huellas, identificación del hardware, modelo de GPU y la relación entre la tarjeta de pantalla y el nodo de renderizado. El arranque normal de ColorOS permanece separado.

En el servicio HWC3 que recibe las capas de SurfaceFlinger, las capas de dispositivo compatibles se importan con Gralloc4. El compositor respeta las cercas, el paso de filas, el recorte, el orden, la opacidad, los reflejos y las rotaciones. Las capas protegidas y formatos ajenos al contrato quedan fuera del procesador GLES. El contenido que puede pertenecer a la animación inicial conserva la ruta optimizada anterior. Este criterio es conservador y también puede dejar por software pantallas con márgenes negros.

La ruta acelerada usa EGL 1.5, OpenGL ES 2.0, Mesa 22.1.7, Zink y el HAL Vulkan de la GM9446. Exige el identificador del controlador y verifica una mezcla de calibración antes de copiar ningún resultado real. La composición usa una superficie fuera de pantalla y devuelve el resultado con `glReadPixels` a un búfer de trabajo. Sólo lo publica después de terminar y liberar el contexto del hilo. La salida y el orden de retiro de búferes pertenecen al compositor de 31g. Si un lote necesita una ruta incompatible o la inicialización falla, se conserva el camino anterior.

Quedan dos costes importantes, las subidas de texturas desde la CPU y el retorno sincronizado de la imagen completa. La aceleración de las aplicaciones mediante HWUI, la composición de capas marcadas como cliente y la presentación sin copias requieren verificaciones independientes.

## Controles locales

- El programa de prueba de PC, con llvmpipe, comparó imágenes a 64 × 64, 37 × 17 y 1080 × 2400. Probó 8 transformaciones, recortes, 3 tipos de mezcla, formato RGB565, fuentes con relleno y 14 entradas rechazadas por resolución. Se repitió con sanitizadores de dirección y comportamiento indefinido.
- La VM ARM64 usó el kernel 31 y el enlazador de Android 14 con las bibliotecas del volumen de sistema y los APEX de runtime y VNDK 31. Con el perfil de CPU Cortex-A57 el proceso terminó con señal 4 antes de entrar al programa. Con Cortex-A76 se cargaron las dependencias y los puntos de entrada de EGL, Zink y el HAL. Tres intentos sin nodo de renderizado conservaron intacto el búfer de prueba. La VM carece de PowerVR y esta comprobación no inicia la interfaz completa.
- El ensayo de empaquetado de 31i pasó seis pruebas. Sólo permite el destino recovery del CPH2205 previsto. El lanzador mantiene el límite de preparación de 240 segundos y la supervisión inicial del traspaso. Una vez que inicia Android no hay reinicio programado.
- La revisión previa de 31h encontró que el servicio del fabricante carecía de lectura de la propiedad de arranque. En 31i se retiró esa dependencia. El observador original de Android inicia las mediciones después del arranque. La política conserva su huella `422f6d1ed289a803c608a037f36e677955133d1c8aea41143a6a69afdf6dc403`.

## Cómo leer las mediciones

El compositor sólo suma presentaciones después de una lectura GLES correcta y un envío a DRM aceptado. La calibración queda fuera de la suma. El registro de Android conserva localmente cifras anónimas, sin imágenes, texto de la interfaz ni coordenadas. El receptor sólo obtiene dos muestras de 28 bits junto con el estado de entrada ya existente.

| Campo | Interpretación |
| --- | --- |
| `log` | Se encontró el informe de HWC. La ausencia de informe por sí sola no permite concluir que la GPU falló. |
| `wizard_resumed`, `wizard_layer` | El asistente está activo y tiene una capa en SurfaceFlinger. |
| `shown` | Presentaciones GLES acumuladas, con tope de 1 023. |
| `multi` | Subconjunto con varias capas, con tope de 63. |
| `latest_fallback` | Motivo más reciente de uso del camino anterior. Un motivo distinto de cero puede coexistir con cuadros válidos. |
| `mean_cost_floor_ms` | Media acumulada del trabajo de composición en intervalos de 8 ms, con tope de 120 ms. Incluye el inicio de EGL y la copia. No permite deducir FPS del panel. |

Un aumento de `shown` entre dos muestras que identifican el asistente da evidencia de uso continuado en esa pantalla. Si ambos contadores ya están saturados o falta una muestra, no se infiere una diferencia. La observación física del usuario es una comprobación adicional.

## Resultado físico del 31i

Prueba del 24 de diciembre de 2026 a las 01:07 UTC. En las dos muestras hubo un registro del compositor y cero cuadros GLES presentados. En A aparecía el asistente y la última ruta alternativa era 30 (composición del cliente). En B el asistente ya no estaba en primer plano y la última ruta alternativa era 4 (inicio de EGL). No se obtuvo el error concreto de EGL. El usuario vio la interfaz y percibió el rendimiento como software. Android registró 41 pulsaciones y 41 liberaciones, sin paquetes de entrada descartados. Se comprobó el regreso manual a ColorOS F.72 con el 100 % de batería.

La comprobación offline contrastó la imagen entregada, el registro de una única escritura en recovery, los cinco volúmenes verificados, los registros binarios de entrada y el retorno. El registro de instalación no equivale a una relectura de la partición.

- Directorio local `physical-kernel31-gles-20261224T010729Z`. El SHA-256 de su `verification.json` es `99ab90c3a8efff8a5d16b725bf9517770cbca504d9b61dbf17f3e98a2bac7281`.
- La imagen probada conserva la huella `78428943da0edbef71a603a00bd9c33dda35160d160344c6c089af63bde7da72`.

### Qué distingue al 31j

En el código de PowerVR, `PVRSRVDeviceOpen` llama a `PVRSRVCommonDeviceInitialise` al abrir por primera vez un dispositivo en estado INIT. La función `OSLoadFirmware` emplea `request_firmware_direct`. El diagnóstico 22 hacía esta primera apertura mientras aún estaba disponible el firmware del entorno de recovery. El 31i comprobaba el registro del módulo y posponía la primera apertura hasta Android.

El 31j adelanta únicamente esta parte del arranque. Utiliza el dispositivo de renderizado identificado, consulta la versión DRM 1.13.5776728, cierra el descriptor y retira el nodo temporal. Antes de aceptar Android exige inicio del firmware, inicialización completa, paso 110 de energía y ausencia de errores. El código de arranque modificado está en `handoff/ram14/power_gpu.h`. El paquete de Android conserva los mismos 3 215 290 368 bytes y el mismo SHA-256 `a21068eafbeb1989ba66cc5191da64cdcbd479175b31de3810c8be0993ab9e3d`. El manifiesto local cambia por la ruta de la carpeta. La prueba local de la primera apertura valida la ABI LP64 contra los encabezados de libdrm y ensaya una aceptación y 13 rechazos simulados.

### Resultado físico del 31j

La transferencia de los cinco volúmenes sólo empezó después de que el lanzador verificara la inicialización del firmware y la ausencia de errores de energía en el control de arranque. La primera muestra en la bienvenida registró el código 4 y cero cuadros por GPU. La segunda dio 30 y cero cuadros. Adelantar la apertura por sí sola fue insuficiente. El usuario percibió una mejora pequeña con muchos tirones. El lector de Android recibió 70 pulsaciones y 70 liberaciones, sin paquetes descartados. El FT3518 registró un error de protocolo sin detener su sondeo.

Después de la observación, el usuario informó que el escritorio quedaba negro y que algunas veces volvía el logo seguido del asistente desde el principio. Las dos muestras no ubican ese fallo tardío. En la VM 112 ya se vio una señal 11 de `system_server` al solicitar el escritorio. La reaparición del logo en el panel físico no basta para atribuirle esa misma causa. Se confirmó de nuevo el arranque normal de ColorOS F.72 con el 100 % de batería.

- Sesión `physical-kernel31-glesj-20261224T012414Z`. SHA-256 del recibo `db65411f42305ede6e7532cf36ed7b61b3d0ac88e64032d7ee09161307202ab0`.
- Imagen de recovery `51964dbc662a7f0d1052d88e1088a55e934b0cbda37e671bb013a66bbf1284e5`.

## Diagnóstico 31k

El volumen de Android declara `ro.vndk.version=34`. La prueba de enlace de 31i utilizaba el conjunto de 31. Se extrajo de la imagen de Motorola la carga útil de `com.android.vndk.current.apex` y se confirmó el nombre interno `com.android.vndk.v34`. Los 19 nombres de VNDK usados por la cadena privada están disponibles y los diez que se resuelven desde el sistema aparecen en la lista LLNDK. En QEMU, la selección restringida de bibliotecas enlazó 93 binarios. El ensayo emula la separación de bibliotecas, sin reproducir todos los servicios de Android ni el hardware.

El diagnóstico mantiene en memoria el módulo Zink de la misma ruta mientras EGL se inicializa. El cliente Vulkan de Zink informa de la última fase y una categoría numérica. Cuando hay un fallo al arrancar, se conserva el motivo aunque los fotogramas siguientes se compongan en el cliente. Los textos del enlazador permanecen en el proceso. En una VM con todas las bibliotecas y sin PowerVR se registró la fase 7, correspondiente a la ausencia del nodo de renderizado. En otra VM se omitió `libusc.so` del archivo de prueba y se registró la fase 5 con el detalle 30. En ambos casos se conservó el contenido del destino.

En `BRINPUT/4` cada muestra sigue teniendo 28 bits. Si hay cuadros, muestra los contadores de presentación y la media de tiempo. Si todavía no hay cuadros, informa del motivo, la etapa de inicialización, la categoría del error y los cuatro bits bajos del código EGL. El observador también identifica si hay evidencia de dos inicios del sistema Android en el registro circular, si se reanudó la actividad HOME, si aparece una capa del lanzador o si hay un cierre o una espera excesiva de un componente. Los registros son parciales y un indicador ausente no excluye fallos fuera de ese intervalo.

## Retorno inesperado a la configuración

Revisión de las consolas de QEMU con [revisar_reinicios_vm.py](revisar_reinicios_vm.py). Se cuentan una sola vez las líneas idénticas que se repitieron en el registro.

| VM | Señales 11 distintas en `system_server` | Inicios de bootanim | Procesos de sistema distintos identificados por Zygote |
| --- | ---: | ---: | ---: |
| 98 | 1 | 2 | 1 |
| 107 | 1 | 2 | 1 |
| 112 | 1 | 2 | 2 |

En las tres consolas, el hilo de la señal se llama `Thread<00>`. La biblioteca de software `vulkan.pastel.so` que se incluye en el volumen del 31k contiene la plantilla `Thread<%.2d>`. Ninguna de las tres consolas incluye la primera trama de una traza nativa de Android. Esta coincidencia no identifica el origen exacto de la señal. La VM 112 documenta que Zygote creó un segundo proceso del sistema dentro del mismo arranque. Estos resultados no prueban que ocurriera lo mismo en el Reno5 Lite. Para estudiar el escritorio hacen falta registros que abarquen la salida del asistente y distingan su finalización, la reanudación de HOME y la presencia de una superficie visible.

## Resultado físico del 31k y cambio del 31l

En la sesión `physical-kernel31-glesk-20261224T014233Z` se recibieron dos muestras válidas del servicio de composición. Las dos registraron la etapa 23, `sync_permissions`, con detalle 13 (`EACCES`) y `EGL_NOT_INITIALIZED` (`0x3001`). El código había cargado el HAL Vulkan, validado su interfaz de módulo y comprobado el nodo de renderizado. La comprobación de lectura y escritura de `/dev/pvr_sync` falló antes de llamar a `open("vk0")` del HAL. La instrumentación de 31k detiene la ruta GPU allí. No se puede afirmar que ésa fuera la única causa en los ensayos anteriores.

Ambas muestras dieron cero cuadros por GPU. El asistente estaba reanudado y con capa en A. En B seguía la capa y faltaba la marca de actividad reanudada. No se observó una segunda señal de inicio del sistema en el registro consultado. Eso no excluye un fallo posterior ni acredita el escritorio. El lector no registró gestos en esta sesión.

En la consola de la VM 112 se ve que `ueventd` intenta importar `/vendor/etc/ueventd.rc` y recibe «No such file or directory». La configuración de sistema tiene la misma huella que la del volumen probado. El lector local [verificar_sinc.py](verificar_sinc.py) contrasta la importación, el mensaje binario, el conjunto de archivos y los cambios del lanzador.

En el 31l se añadió una regla al volumen temporal de fabricante para que Android mantenga `/dev/pvr_sync` con el modo `0660`, propietario `root` y grupo `graphics` que ya usaba el preparador de recovery. No hay comodines ni cambios en otras entradas. El archivo de 33 bytes es de sólo lectura, con etiqueta `vendor_configs_file`. El programa que entrega Android verifica la ruta de montaje, el tipo, la longitud y el modo. Las otras cuatro imágenes, el controlador, las bibliotecas de gráficos, las aplicaciones, el firmware y la política SELinux son idénticos a 31k.

El análisis offline de la política confirmó que `ueventd` puede leer ese tipo de configuración y que el servicio de composición puede utilizar dispositivos de tipo `gpu_device`. En la prueba de ABI bajo QEMU, Bionic resolvió `root` como UID 0 y `graphics` como GID 1003, el mismo grupo del proceso gráfico. Se probaron 93 binarios, 3 llamadas sin GPU que dejaron el destino intacto y la identificación correcta de la ausencia del nodo. Este ensayo no simula el dispositivo PowerVR ni demuestra el resultado de la enumeración en el teléfono. Las seis pruebas de empaquetado pasaron tras actualizar la comprobación de inventario para exigir las 27 bibliotecas y el único archivo de configuración adicional.

El usuario vio la bienvenida estable en 31k. Tras salir manualmente se reconoció de nuevo ColorOS F.72 con batería al 100 %. La lectura de referencia en F.72 mostró `/dev/pvr_sync` y `/dev/dri/renderD128` con etiqueta `gpu_device`, ambos en modo `0666`. El 31l mantiene la regla más restringida `0660` para el grupo de gráficos y no modifica los nodos de ColorOS.

## Primeros cuadros físicos del compositor en 31l

Sesión `physical-kernel31-glesl-20261224T020057Z`. El cambio de configuración de `ueventd` permitió superar la comprobación de acceso observada en 31k. El mismo servicio realizó la calibración y empezó a presentar capas reales en el panel. El contador se incrementa sólo tras el retorno exitoso de GLES y la entrega del cuadro al dispositivo de pantalla principal. Excluye la calibración. La interfaz mantiene rutas por software para las capas incompatibles.

| Muestra | Cuadros GLES acumulados | De varias capas | Actividad y capa del asistente | Costo medio acumulado de composición |
|---|---:|---:|---|---|
| A | 80 | ≥63 | Ambas | ≥120 ms |
| B | 835 | ≥63 | Ninguna de las dos identificada | 96 a menos de 104 ms |

Hubo 755 presentaciones adicionales. El usuario informó que había avanzado de pantalla, que los colores eran correctos y que seguía habiendo tirones. El umbral estricto de `hwc_setup_proof` exige ver la actividad y la capa del asistente en ambos cortes. Permanece en falso para esta sesión. El campo de múltiples capas se satura en 63. El costo se redondea hacia abajo en tramos de 8 ms hasta 120 ms e incluye la primera inicialización. No equivale a los FPS del panel. El flujo táctil registró 21 pulsaciones y 21 liberaciones, sin pérdidas. Se comprobó el regreso a ColorOS F.72 con el 100 % de batería. No se midieron HWUI, la finalización del asistente ni el escritorio.

## Actualización por franjas en 31m

En `work/bloodrose/physical-ui-gpu-31m` se mantuvieron el mismo servicio HWC3 y la misma regla para la sincronización. El inventario de 142 entradas del volumen de gráficos sólo cambia `lib64/libbr_gles.so`. Se conserva la caché local de texturas y se comparan los bytes útiles de cada recorte. Con un máximo de 24 MiB de memoria privada adicional, la capa sólo sube las filas distintas. El recorte de GLES y la lectura cubren la unión vertical de los cambios de todas las capas. Se leen filas completas y se mezcla cada capa que corresponda, incluso cuando los cambios sólo afectan a una. La salida restante procede del último resultado validado. Una geometría distinta, una caché insuficiente o una banda vacía provocan la composición completa. Al escalar o rotar una capa modificada se incluye toda su extensión vertical.

Las pruebas de `test_bands.py` usan el procesador en WSL. Ejecutar `python3 -B test_bands.py` desde el directorio de 31m con el usuario de compilación. Las dos versiones dibujaron 295 cuadros con 93 984 623 píxeles idénticos. Se comprobaron recortes, paso de fila, cambios de puntero, mezclas, rotaciones, desplazamientos de una fila y el caso que sobrepasa el presupuesto de memoria. También se ejecutó con AddressSanitizer y UndefinedBehaviorSanitizer, sin análisis de fugas. El ensayo de ABI `dyn-08` en ARM64 cargó 93 ELF y conservó el destino ante la ausencia del dispositivo físico. La comprobación de ABI no mide rendimiento.

### Medición del 31m en el teléfono

En `physical-kernel31-glesm-20261224T021543Z` se observaron 77 y 290 presentaciones. El costo medio acumulado pasó de [88, 96) a [72, 80) ms. Se registraron 9 contactos completos sin pérdida. El usuario indicó que seguía viendo la lista abierta, con tirones y sin rastros. En el primer corte se detectaron actividad y superficie del asistente. En el segundo no se identificó ninguna de ellas, por lo que la prueba de crecimiento dentro del asistente queda sin confirmar. La mezcla de pantallas y el movimiento de cada prueba difieren y no se puede atribuir un porcentaje exacto de mejora al cambio. El Oppo volvió a ColorOS F.72 con el 100 % de batería.

## Perfil de tiempo del 31n

El servicio conserva el mismo verificador de presentaciones. El nuevo mensaje `BRINPUT/5` separa las muestras por 26 segundos después del primer informe. En cada muestra positiva se mantienen los 10 bits del contador total y se limita el contador de varias capas a 7. Tres bits de ese contador y tres del campo de aplicación describen los tiempos medios de preparación y carga de texturas y de espera en `glReadPixels`. Cada intervalo incluye el límite inferior y excluye el superior. Se rechazan las cifras de tiempo si su número de cuadro difiere en más de 16 del contador del compositor. Las marcas del asistente, la capa de pantalla y el inicio repetido del sistema permanecen independientes de estos intervalos. El estado de HOME sólo se transmite cuando no hay presentaciones GLES. No se guardan píxeles, nombres de pantallas ni datos introducidos por el usuario en la telemetría.

### Medición del 31n en el Reno5 Lite

La sesión `physical-kernel31-glesn-20261224T022809Z` cumplió el criterio definido antes de los ensayos. En los dos cortes Android señaló la actividad del asistente reanudada y una capa suya en SurfaceFlinger. El contador acumulado de presentaciones GLES aceptadas en el panel subió de 63 a 101. Son **38 presentaciones adicionales** entre las dos lecturas. Los dos contadores de varias capas estaban ya en su tope de 7, por lo que no se puede calcular cuántas presentaciones nuevas combinaron varias capas. El usuario confirmó el retorno a la bienvenida al cerrar la lista.

| Media acumulada medida | Primer corte | Segundo corte |
|---|---:|---:|
| Preparación, comparación y envío de texturas | [32, 48) ms | [32, 48) ms |
| Lectura síncrona, incluida la espera del trabajo gráfico | [16, 32) ms | [16, 32) ms |
| Recorrido del compositor, incluida la preparación inicial | [96, 104) ms | [96, 104) ms |

Los tiempos parciales cubren el trabajo de dibujo posterior a la calibración. La medición exterior además incluye bloqueo, importación, activación de contexto y copia final. El número de presentaciones en una ventana con tiempo inactivo no mide la frecuencia de refresco ni los FPS al deslizar. Se recibieron 9 pulsaciones y 9 liberaciones en 186 paquetes de entrada, sin descartes del lector. El controlador del FT3518 contó un error de protocolo (71) sin detenerse. No se atribuye a este incidente la lentitud. Se comprobó el retorno a ColorOS F.72, batería al 100 %.

El resultado demuestra composición acelerada de capas compatibles. El test mantiene el dibujo de las aplicaciones separado, con ANGLE y SwiftShader. No se ha verificado la aceleración de HWUI, la transición al escritorio ni una presentación sin copia. La comprobación se puede repetir localmente con `python -B verificar.py`, sin conectar el teléfono.

## Seguimiento de capas móviles en 31o

En el 31m y el 31n bastaba un cambio de posición en una capa para invalidar todas las cargas. El 31o conserva los recortes que siguen teniendo la misma forma, formato y desplazamiento en la caché y vuelve a comparar su contenido. Recompone la unión de las franjas verticales del rectángulo que se retira y del nuevo. Esto incluye cambios de color, opacidad, recorte, escala, desaparición, pérdida de visibilidad y cambios de orden. Si se mueve el límite entre dos recortes almacenados se vuelve a cargar la textura que perdió su posición. Se mantiene el máximo de 24 MiB y el camino completo ante una geometría de destino nueva o fuera del presupuesto.

En `work/bloodrose/physical-ui-gpu-31o`, ejecutar `python3 -B test_bands.py` en WSL valida el renderizado de referencia del 31l y compara con el 31n en una prueba de movimiento. La primera prueba produjo 339 cuadros idénticos (151 065 757 píxeles) y se repitió con sanitizadores. En la segunda se movió una capa sintética translúcida de 40 × 40 sobre un fondo estático de 1080 × 2400. Excluida la carga inicial, para 24 desplazamientos de 12 filas el número de bytes de textura enviados a GLES bajó de 248 985 600 a cero y los solicitados a `glReadPixels` bajaron de 248 832 000 a 5 391 360. Las dos salidas coincidieron en 62 208 000 píxeles. Sigue habiendo comparación en CPU y copia de salida. Estas cifras corresponden a solicitudes de la API en la PC, no a tráfico físico de memoria medido en el Oppo. La VM sin GPU pasó la prueba de carga `dyn-10`.

### Resultado físico del 31o

En `physical-kernel31-gleso-20261224T023958Z`, el usuario notó el movimiento un poco más fluido. El lector de Android entregó 9 pulsaciones y 9 liberaciones y no descartó paquetes. El contador de errores del FT3518 quedó en cero.

| En el teléfono | 31n | 31o |
|---|---:|---:|
| Actividad y capa en ambas muestras | Sí | Sí |
| Contador acumulado al inicio y al final | 63 → 101 | 32 → 99 |
| Presentaciones adicionales | 38 | 67 |
| Preparación y subida, media al final | [32, 48) ms | [16, 32) ms |
| Lectura de píxeles, media al final | [16, 32) ms | [16, 32) ms |
| Composición completa, media al final | [96, 104) ms | [72, 80) ms |
| Paquetes del lector táctil | 186 | 48 |
| Errores de protocolo del FT3518 | 1 | 0 |

Los intervalos de costo final y de preparación son inferiores en 31o. El tiempo de lectura quedó en la misma franja. Aunque hubo nueve contactos en cada ensayo, la duración y la trayectoria no fueron idénticas. No se infiere una ganancia porcentual exacta, ni se convierten los contadores en FPS. La fluidez, la ausencia de artefactos en todos los menús y el inicio del escritorio siguen sin demostrarse.

[Comparar las dos mediciones](comparar_interfaz.py) con `python -B comparar_interfaz.py` desde esta carpeta en la PC del proyecto. Se leen los mensajes originales, los inventarios y los programas de arranque. Se comprueba que sólo cambió la biblioteca del compositor en las imágenes servidas. Para validar el retorno a ColorOS por separado, usar `python -B verificar.py` y consultar los ensayos archivados.

El usuario reinició el Oppo manualmente. Se comprobó el arranque normal del CPH2205 en ColorOS F.72 con batería al 100 %. El recibo del 31o pasó la validación completa de la sesión física. La siguiente prueba de compatibilidad se documenta en [AHB-31.md](AHB-31.md).

## Compatibilidad de los búferes en el 31p

El [diagnóstico de AHardwareBuffer](AHB-31.md) conservó el transporte de píxeles del 31o. Midió 64 y 114 cuadros de HWC3 y registró el asistente en los dos cortes. Se descartó por el momento la importación directa de AHB en Vulkan. El control de ColorOS anunció importación en 36 consultas externas, pero en las 36 faltó el tipo AHB en la máscara de compatibilidad. El ensayo en recovery condensaba dos indicadores en uno. Sigue siendo necesario medir el renderizado de las aplicaciones por separado.

## Copia de salida por filas en el 31q

Se mantuvo la composición con EGL y OpenGL ES. En el 31o y el 31p el área leída de GLES se reducía, pero quedaba una copia completa de 10 368 000 bytes por presentación desde la memoria de trabajo hasta el búfer privado de Gralloc del servicio. El 31q calcula la misma imagen y limita también esta última copia. El paso posterior de Gralloc a simpledrm sigue existiendo.

La función `br_compose_retained_v2` sólo acepta una salida conservada si el número de serie coincide con la última imagen, las dimensiones y el paso de fila. El servicio asocia el número a una sola asignación y lo consume en cada intento. No se utiliza una dirección como prueba de identidad. Sólo se guarda el nuevo número tras una presentación DRM correcta del camino GLES en la pantalla principal. El dibujo de cliente, un fallo, otra asignación o un cambio de matriz de color exigen la copia completa. Con la misma matriz sólo se transforman las filas recién escritas. El camino anterior `br_compose_v1` sigue dando una imagen completa a los clientes sin historial.

Copia separada en `work/bloodrose/physical-ui-gpu-31q`. El servicio y `libbr_gles.so` son las dos únicas entradas distintas frente al inventario gráfico de 31p. El código de FT3518, los binarios de PowerVR, Zink, el kernel, la política y la regla de sincronización se conservan. El cambio de observador está en el lanzador de RAM.

### Comprobación local

En WSL, desde la carpeta del 31q, `python3 -B test_bands.py` ejecuta llvmpipe con fuentes sintéticas. Las 339 imágenes de compatibilidad coincidieron con la referencia en 151 065 757 píxeles. Se comprobaron además 192 cuadros con salida conservada y **250 057 824 píxeles idénticos**. Se repitieron con AddressSanitizer y UndefinedBehaviorSanitizer, con análisis de fugas desactivado. Los casos incluyen cambios de color con una operación de prueba no idempotente, pantalla recreada, fallo de presentación, entradas rechazadas, relleno entre filas y escrituras intercaladas. La prueba de color comprueba qué filas se transforman, sin simular la precisión de la biblioteca de Android.

Con una capa de 40 × 40 que avanza 12 filas sobre un fondo de 1080 × 2400, los 24 desplazamientos requirieron 5 391 360 bytes de copia de salida en vez de 248 832 000, tanto para un paso de 4320 bytes como para uno de 4352. El cálculo usa la extensión de las filas escritas por la función y excluye el primer cuadro. Es un patrón sintético, no una medida de ancho de banda, temperatura ni FPS del teléfono.

En la VM ARM64, `dyn-13` y `dyn-14` cargaron el entorno de Android 14 sin GPU. La falta de dispositivo dejó intacto el destino de prueba e invalidó el número de serie. El segundo caso detectó además la ausencia de la biblioteca de compilación de sombreadores.

### Interpretación de BRINPUT/7

La suma de filas conservadas se hace después de cada presentación GLES correcta del panel principal. En cada muestra, el indicador 0 significa que faltan datos. Los valores 1 a 50 indican el porcentaje acumulado de filas cuya copia se evitó, redondeado hacia abajo en pasos de dos puntos porcentuales. El rango 1 significa del 0 % a menos del 2 %. El valor 50 significa del 98 % a menos del 100 %. Las rutas de software y las presentaciones fallidas quedan fuera. Los 13 códigos restantes están reservados y se rechazan. La cuenta no indica carga de GPU ni ahorro sobre todas las copias del sistema.

En los comprobantes de compilación originales de 31n, 31o y 31p quedó una descripción heredada de 96 segundos. Los programas y los comandos integrados especifican una pausa de **26 segundos** después de entregar la primera muestra, más el tiempo de consulta. La descripción del 31q se deriva del comando. No se modificaron los comprobantes históricos ni se convirtieron los incrementos de cuadros en FPS.

### Resultado físico del 31q

La sesión `physical-kernel31-glesq-20261224T032632Z` confirmó el asistente en primer plano y su capa en los dos cortes. El usuario vio el punto y el texto limpios. La fluidez le pareció similar. El lector recibió nueve pulsaciones y nueve liberaciones en 96 paquetes sin descartes. El FT3518 no informó errores. No se observó otro inicio del sistema en las dos muestras del asistente.

| Métrica acumulada | Primer corte | Segundo corte |
|---|---:|---:|
| Cuadros presentados de HWC3 por GLES | 73 | 128 |
| Media del tiempo de composición | [88, 96) ms | [80, 88) ms |
| Filas de la copia final que se pudieron conservar | [16, 18) % | [32, 34) % |
| Ahorro acumulado de copia en bytes, límites inclusivos | 121 098 240 a 136 231 200 | 424 673 280 a 451 211 040 |

El contador avanzó en **55 presentaciones**. La segunda muestra ya incluye la primera. El porcentaje del segundo corte equivale a evitar entre 98 304 y 104 447 filas de las 307 200 que se habrían copiado con el algoritmo anterior en 128 cuadros. Se cuentan 4 320 bytes útiles por fila. Es una reducción del trabajo de copia en CPU. No mide memoria libre, ancho de banda del bus ni tiempo de dibujo de cada aplicación. El contador de varias capas ya estaba saturado en 7 al inicio. No se deduce su variación. La media final incluye la primera inicialización y excluye el envío posterior a DRM. Las ventanas de interacción difieren entre pruebas. El tiempo del 31q fue menor que el del 31p y mayor que el del 31o. Los datos no establecen una mejora de FPS.

[Comprobar las filas conservadas](verificar_filas.py) con `python -B verificar_filas.py`. El programa coteja las fuentes del laboratorio, identifica las dos diferencias de inventario, verifica los registros de compilación y reconstruye los intervalos desde la señal USB original. En la PC se comprobó que los cuatro segmentos cargables del lanzador son idénticos antes y después de corregir la descripción del intervalo de muestreo. Cambiaron metadatos de depuración y la tabla de símbolos del ELF. La versión usada en el Oppo es la corregida.

El usuario hizo el reinicio manual y el host confirmó el CPH2205 en ColorOS F.72 al 100 % de batería. La comprobación de la sesión incluye el registro de la única escritura, en recovery. Se conservó ese recovery sin relectura. El informe de la sesión se verificó con la huella `569eb5ecb294b74216e85bc2f9c3ea146ab84c6ea5d7daa3c47cc60405d51343`. Los seis controles del paquete pasaron antes de la escritura.
