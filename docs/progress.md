# Avances y alcance de las pruebas

El [informe del 24 de diciembre](laboratorio/GPU-kernel31/AVANCE.md) recoge el primer dibujo físico y la composición por GLES en el asistente. La [bitácora del compositor](laboratorio/GPU-kernel31/GLES-31i.md) distingue el trabajo de HWC3 del dibujo de las aplicaciones.

El [informe del 21 de diciembre](phone-2026-12-21.md) recoge las sesiones de Android y el táctil en el Oppo. La [bitácora de PowerVR](powervr-2026-12-21.md) distingue identificación, carga del controlador y renderizado.

Este documento conserva la prueba histórica del kernel #8 del **2 de diciembre de 2026**. El seguimiento del día 4 cubre [el arranque de Android](android-bringup-2026-12-04.md) y [las pruebas de gráficos y táctil](graphics-touch-2026-12-04.md). El día 5 se verificó [la animación en QEMU y se documentó el primer intento físico de #14](recovery-bootanimation-2026-12-05.md).

## Kernel probado

El kernel #8 conserva ACK 6.6.89 y añade el perfil pasivo de dos LDO del MT6360 sobre la adaptación previa del SoC MT6779. El árbol aplicado es `f4b2e0e4e29b0c72a58e8dc1910190c12a354ca9`.

Identidades de los artefactos privados verificados:

| Artefacto | SHA-256 |
| --- | --- |
| Image, 34 785 792 bytes | `666f58de9ba8766d0f58a7a81ee80aacb6c3213304105f8db845959dc736cb96` |
| Configuración / IKCONFIG idénticos | `2438857340e88539b0cdbcf7ad7163008445a57d981bfc784c903b323446c1bd` |

Se validaron cabecera ARM64, configuración realmente embebida, metadata de componentes integrados, dos objetos AArch64 y sus comandos efectivos con KCFI/SCS/x18. El kernel se compiló con Clang/LLD 19.1.7 y pahole 1.30. Frente al kernel #7 se activan MFD_MT6360 y el observador privado; cinco opciones hijas pasan a figurar explícitamente como deshabilitadas. El controlador regulador MT6360 genérico y MMC_MTK siguen deshabilitados.

La verificación inicial contaba dos copias idénticas del banner como identidades distintas. Un verificador separado corrigió únicamente ese conteo, mantuvo el hash del constructor y dejó registrada su propia procedencia. No fue necesario recompilar ni cambiar Image o configuración.

## Ensayo físico del perfil pasivo

Se realizó una ejecución del kernel #8 desde recovery, con tres capturas estrictas de esa ejecución. El banner observado coincide con el del artefacto preparado; no se presenta esto como un readback SHA del kernel desde la partición.

El controlador nativo hizo cinco lecturas fijas: identidad PMU y cuatro operaciones CRC del banco LDO. El helper de usuario no realizó transacciones I²C: verificó el perfil y los dos proveedores usando sysfs y la muestra almacenada durante el probe.

| Proveedor | Ajuste nominal decodificado | PG y solicitud software de la muestra |
| --- | --- | --- |
| LDO3 / VMC | 3 000 000 µV | PG deshabilitado, solicitud de habilitación software falsa |
| LDO5 / VMCH | 2 950 000 µV | PG deshabilitado, solicitud de habilitación software falsa |

Son registros almacenados y estados de una muestra. No equivalen a voltajes medidos, no prueban que una salida física esté a cero y no validan encendido de raíles, IRQ, OCP, suspensión o microSD. Los contadores y el perfil no mostraron intentos de cambiar la alimentación en esta prueba.

Los cuatro diagnósticos terminaron con salida cero; la repetición del linker también. El BPF de diagnóstico sólo crea ARRAY y carga SCHED_ACT, sin adjuntar un programa. Después se observó fastboot en el OPPO seleccionado y el arranque normal de ColorOS F.72 / Android 13, con su kernel 4.19.191+. No se restauró el recovery original.

## MicroSD y errores encontrados

MMC01 pasó pruebas host, pero la revisión independiente encontró un IRQ que podía retener el lock indefinidamente ante eventos persistentes. MMC02 incorpora un presupuesto de procesamiento, apagado de IRQ y entrega terminal acotada. Otra revisión reprodujo accesos MMIO durante el apagado de clocks; se añadió publicación explícita del estado de acceso antes de apagar los clocks.

MMC02 tiene 226 casos C host y objeto ARM64 compilado, con revisión independiente. Sigue siendo un candidato **offline**: no se incluyó en el kernel #8 y no se probó con tarjeta. Quedan inicialización del board, alimentación activa, pinctrl, DT, handoff, compilación integrada y validación física.

## Android y gráficos

Los binarios Motorola de diagnóstico ejecutados anteriormente no son un boot del framework. El hardware OPPO utiliza una pila PowerVR/ION; el donante Motorola usa otra pila de hardware. Cambiar una propiedad no resuelve esa diferencia.

El cliente gralloc HMI preparado se limita a identificar el módulo. Tiene compilación Bionic ARM64 y pruebas host, pero no se ejecutó en el teléfono. `dlopen`, `dlclose` y el arranque del proceso pueden ejecutar inicializadores; no se afirma ausencia global de efectos.

Las comparaciones VINTF host de investigación conservan 88 instancias HAL sin cobertura. Los ensayos documentados con kernel #7 y con configuración stock 4.19 no muestran errores de requisitos kernel en sus respectivos fixtures, pero el resultado completo sigue fallando. No es certificación de compatibilidad ni prueba de Android iniciado.
