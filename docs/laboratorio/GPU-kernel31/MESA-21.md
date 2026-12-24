# Mesa en el kernel 31 de BloodRose

> Este registro describe el laboratorio original. Las recetas que usan capturas, volúmenes, herramientas o rutas privadas requieren esos archivos locales. Para comprobar la copia pública, consulta [las instrucciones del repositorio](../../../proof/README.md).

**Resultado físico del 24 de diciembre de 2026 UTC.** En el Reno5 Lite CPH2205, la PowerVR Rogue GM9446 dibujó dos imágenes con Vulkan y otras dos con OpenGL 2.1 a través de Mesa 22.1.7 y Zink. Los 32 768 píxeles coincidieron con las referencias. La prueba se ejecutó fuera de pantalla en el kernel Linux 6.6.89 de BloodRose, dentro de la recuperación. El dispositivo terminó de iniciar ColorOS F.72 a las 00:08:51 UTC.

## Qué ocurrió durante el arranque

El `probe-21` usa el mismo módulo firmado y el mismo proveedor Vulkan que el [primer control de dibujo](BASE-19.md). Primero se ejecuta Vulkan y después se inicia un segundo proceso para Mesa. El diagnóstico lee los contadores del controlador al final de cada proceso. OSMesa crea el contexto OpenGL de escritorio y Zink traduce las operaciones a Vulkan. El proveedor de F.72 envía el trabajo al DDK de la GM9446.

| Medida en el mismo arranque | Control Vulkan | Incremento con Mesa | Total |
| --- | ---: | ---: | ---: |
| Imágenes | 2 | 2 | 4 |
| Píxeles comprobados | 24 576 | 8 192 | 32 768 |
| Contextos del controlador | 1 | 1 | 2 |
| Envíos TA/3D aceptados | 2 | 2 | 4 |
| Llamadas al controlador | 640 | 887 | 1 527 |

El informe final midió 807 llamadas de memoria, 1 010 resultados correctos en las operaciones instrumentadas, 192 mapeos para CPU y 12 ciclos completos de alimentación. Ninguna llamada fue rechazada. El proceso de Mesa terminó con código 0, sin señal, y completó sus nueve etapas. Los contadores de entrada y salida de energía coincidieron. Estos resultados corresponden a una carga breve de diagnóstico.

- Vulkan comprobó dos lecturas RGBA de 128 × 96 e invirtió los colores entre cuadros. Un fotograma obsoleto habría producido 12 288 diferencias.
- El [programa original de Mesa](https://github.com/h0nda1337/mesa-powervr-gm9446/blob/8baf3fbe5ddd7fb80734d1aab0acedfa4bb99e3b/demo/rose_zink.c) dibujó cuatro cuadrantes con ocho triángulos por imagen. Desplazó la paleta entre cuadros. Cada imagen de 64 × 64 se verificó a través de `glReadPixels` y del búfer frontal de OSMesa. Hubo cero diferencias en ambas lecturas. Cada píxel se cuenta una sola vez en la tabla.
- El cliente acepta únicamente el identificador de fabricante `0x1010`, el dispositivo `0x24208504`, la versión 5776728 y la GPU integrada que se identifica como GM9446. El test se ejecuta en RAM con el usuario 2000, el grupo de gráficos 1003 y el nodo de renderizado. No necesita un escritorio de Android, datos personales, conexión de red ni una cuenta.
- En el registro de escritura sólo aparece `recovery`. Se verificó la vuelta al arranque normal de ColorOS. No se hizo una restauración manual de recovery. La prueba no determina si ColorOS cambió después su contenido.

## Por qué el 20 sigue marcado como incompleto

La demo del 20 salió con código 0, abrió un segundo contexto y añadió dos envíos. Su comprobador de texto había tomado la línea de advertencia de una captura de ColorOS donde el programa de recolección usó `strip()`. La función `check_base_requirements` de `zink_screen.c` escribe un espacio tras cada función ausente, incluso la última. Se recibieron 670 bytes y la comparación quedó en la etapa 4. No se conservó el texto crudo de aquel proceso. Los contadores del 20 por sí solos no acreditan los resultados de lectura de la imagen.

El 21 conservó el archivo de ejecución, el programa y el módulo de hardware del 20. El verificador admite el texto exacto de las nueve etapas, con la línea conocida en su posición correcta o sin ella. Se valida por separado una huella calculada para cada caso antes de la prueba. El 21 coincidió con el caso de 670 bytes, con advertencia. El verificador rechaza los tramos recortados, las mutaciones de un byte y los errores de salida. Los resultados del 20 siguen intactos en el [registro de pruebas](verification.json).

## Límites de esta ruta

El proveedor de F.72 carece de tres funciones que esta versión de Zink espera, `fillModeNonSolid`, `VK_EXT_custom_border_color` y `VK_EXT_line_rasterization`. La advertencia sigue activa. Estos dibujos usan triángulos rellenos y no prueban los modos ausentes. Zink utiliza el controlador Vulkan y firmware de F.72. La prueba no utiliza el controlador Vulkan nativo de Mesa para PowerVR.

Los 30 FPS de la [rosa animada](https://github.com/h0nda1337/mesa-powervr-gm9446/blob/8baf3fbe5ddd7fb80734d1aab0acedfa4bb99e3b/docs/panel.md) se midieron en ColorOS. Esta prueba de BloodRose mide exactitud. No demuestra una velocidad de animación, una mejora en los tirones del asistente ni la composición de la interfaz de Motorola.

## Cómo comprobarlo sin encender el teléfono

Desde esta carpeta en PowerShell, con el laboratorio original instalado en esta PC, ejecuta lo siguiente.

```powershell
python -B .\verificar.py
wsl.exe -d BloodRose-Ubuntu-24.04 -u bloodrose -- python3 -B ./reconstruir.py --mesa
```

El [verificador de Windows](verificar.py) coteja las fuentes fijadas, los informes de USB, las imágenes, las escrituras registradas y la vuelta a ColorOS. Recalcula la referencia de Mesa. En `verification.json`, `offscreen_verified` indica el control Vulkan y `mesa_zink_verified` indica la demo adicional cuando se intentó. La [comprobación de WSL](reconstruir.py) también verifica los dos enlaces del programa ARM64 y las tres pruebas de carga con QEMU. Ningún comando abre ADB o fastboot.

| Elemento | SHA-256 |
| --- | --- |
| Programa de control de ColorOS, enlace original | `bba3dd2a769086f901e36eb88e83f8e71950a60487287ce790c6fd287236f317` |
| Cliente privado de Zink para recovery | `a940713bc45112c30694b149955cf51b333b036a77b446747ad2e8fa0d08a805` |
| Librerías y programas en RAM del 20 y el 21 | `077999833bfc15e1ab76a01b34dc6d6d56b0c052f6b2684334260d5815480c39` |
| Referencia del texto de Mesa y resultado físico del 21 | `98dd5ca184b858bf0dd0c3145b07a42d4232cd748bdcdb2419edb0c8d42f2dae` |
| Paquete del 21, `build.json` | `f49faf3cdbe97aa3a71cec722f4a5de9bf6e751923ad4a607f9e570f75fd0b0d` |
| Evidencia del 21, `verified.json` | `de2b835b0885803b8543beff4b91fce48a6e4aa4d5aec619b454a43e074a36d9` |

## Archivos y continuidad

La copia de trabajo del 21 es `work/bloodrose/kernel-reference/mt6779-powervr-31/ddk-memory31-09`. La del 20 acaba en `-08`, la del control del 19 en `-07`. Los nuevos cambios están en copias locales. El repositorio público de Mesa contiene el trabajo probado en ColorOS.

| Archivo | Función |
| --- | --- |
| `build_mesa.py` | Comprueba la receta de enlace y 14 entradas de la compilación local de Mesa. Vuelve a enlazar el control de ColorOS, exige la misma huella y genera el cliente privado con zlib estática. Se usó el NDK r27d para ARM64, API 31. |
| `mesa_client.c` | Cliente directo de la interfaz HWVulkan de Android para esta demo de una instancia. Enlazado dentro del ejecutable. No instala bibliotecas en ColorOS. |
| `vk_files.py` y `vk_runtime.h` | Verifican y preparan en RAM los archivos previstos, incluidos 101 ELF de F.72. |
| `vm_runtime.py` y `vm_runtime.c` | En QEMU, la prueba completa identifica el HAL y para por ausencia del nodo de renderizado. Los casos sin archivo o con el archivo alterado paran antes de ejecutar el cliente. |
| `guest.c`, `vk_stage.h` y `zink_check.h` | Comprueban el control Vulkan antes de abrir Mesa, toman la lectura intermedia y validan el texto del segundo proceso. |
| `run_driver.py`, `test_driver.py` y `test_guest.c` | Validan el intercambio USB y el orden de etapas, comprueban el incremento de envíos y rechazan resultados incompletos o modificados. |

El siguiente hito es una superficie EGL sin ventana con GLES 2, textura, shader y cuatro orientaciones. Para compararla sirve el [control de fábrica](https://github.com/h0nda1337/mesa-powervr-gm9446/blob/8baf3fbe5ddd7fb80734d1aab0acedfa4bb99e3b/data/rose-egl-f72.json). La meta del siguiente ensayo es verificar 16 384 píxeles, con contadores de GPU propios. Después se podrán abordar el intercambio de búferes, las señales de sincronización, la salida al panel y los procesos de Android. La demo actual es específica de OSMesa y carece de una ventana nativa.
