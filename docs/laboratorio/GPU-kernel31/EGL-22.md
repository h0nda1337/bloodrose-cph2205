# BloodRose · Prueba física de EGL y GLES

> Este registro describe el laboratorio original. Las recetas que usan capturas, volúmenes, herramientas o rutas privadas requieren esos archivos locales. Para comprobar la copia pública, consulta [las instrucciones del repositorio](../../../proof/README.md).

El 24 de diciembre de 2026 el CPH2205 ejecutó el kernel 6.6.89 #31 y la GPU Rogue GM9446 dibujó a través de EGL 1.5 y OpenGL ES 2.0. Esta prueba arrancó desde recovery. La composición de Android requiere una prueba aparte.

## Qué se comprobó

1. El mismo módulo firmado de la prueba 19 inició la GPU con el firmware y el HAL Vulkan de ColorOS F.72. El control Vulkan produjo dos imágenes de 128 × 96. Los 24 576 píxeles coincidieron.
2. Mesa 22.1.7 abrió Zink con el identificador PowerVR esperado. Un programa GLES enlazó sombreadores GLSL ES 1.00 y aplicó cuatro orientaciones de una textura RGBA de 2 × 2 sobre una superficie de 64 × 64.
3. Las cuatro lecturas de 4 096 píxeles coincidieron con sus referencias. El contador del kernel de envíos TA/3D pasó de 2 a 6. Los contextos pasaron de uno a dos y las llamadas de 640 a 1 574. Hubo cero rechazos y 13 ciclos de alimentación completos.
4. El informe de 710 bytes coincidió con la referencia que incluye el aviso de Zink sobre `fillModeNonSolid`, `EXT_custom_border_color` y `EXT_line_rasterization`. La prueba sólo usa triángulos rellenos y texturas acotadas. El éxito cubre ese subconjunto.
5. Se escribió exclusivamente recovery. Se comprobó el regreso a ColorOS F.72 con el arranque completo y batería del 100 %.

## Revisión local

Desde esta carpeta, `python -B verificar.py --json` compara las huellas, el informe por USB, el registro de la única escritura y el regreso a ColorOS. La ejecución física fue `physical-gpu-survey31-20261224T003045Z` bajo `work/bloodrose`. La preparación está en `kernel-reference/mt6779-powervr-31/ddk-memory31-10`. Las bibliotecas de fabricante y las imágenes permanecen privadas.

| Material | SHA-256 |
| --- | --- |
| Recibo de la imagen de diagnóstico | `94bb57b03f3128891dcffab2eb3f65d3fbf971a3125fb9b3e781ee0b60eb70fb` |
| Prueba física verificada | `232259621f535201bcdea207149e9ce13b5fbcea100306e29de9f9030ad691c1` |
| Programa GLES | `3153b72b43fb95f21f95fe6ae00efe1d57bab84a14aa7ff2ecb913c6ae0a2cf4` |
| Controlador de Zink | `a8691e4cd9a949b86f0a84aa82fcf5a7ea104f94acf6e6ce4bc5e7b771764e42` |
| Informe EGL | `e647f71f6f43a983b248be1f623ebe00ac10c0a2a2e89080beb218efdf65acdd` |

En QEMU se comprobaron los fallos controlados de carga y recursos ausentes o dañados. Los píxeles de PowerVR y los contadores proceden del teléfono. La prueba tampoco mide velocidad, consumo ni aceleración de cada aplicación.
