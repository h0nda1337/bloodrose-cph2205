# Procedencia y avisos

- Android Common Kernel / Linux: base `android15-6.6-2025-06_r1`, commit `ebbf6177d5ae521e9902af2816ef56ff366bccfa`, y sus avisos originales.
- OPPO MT6779 GPL source: referencias de controlador fijadas al commit `235dfa346382bc864a73f37d2753cd491a072570` de [oppo-source/android_kernel_oppo_mt6779](https://github.com/oppo-source/android_kernel_oppo_mt6779). Un repositorio de fabricante es una referencia; no se afirma identidad completa con cada binario del dispositivo.
- AOSP: cabeceras, formatos y herramientas conservan sus avisos y licencias individuales. Las recetas identifican los commits relevantes.
- BloodRose: adaptaciones y herramientas del proyecto, `h0nda1337` y los titulares indicados en cada archivo.

Los comentarios SPDX y los avisos de terceros no se eliminan ni se sustituyen por una declaración de autoría exclusiva. No se incluyen compiladores ni redistribuciones del NDK, firmware, componentes de vendor o bibliotecas de fabricantes.

Los informes públicos son resúmenes de investigación. Una prueba simulada, la resolución estática de símbolos, una compilación o una comparación VINTF parcial no demuestran funcionamiento físico del componente.

## Entrega del 21 de diciembre

Los parches de PowerVR parten del árbol de OPPO indicado arriba, en la carpeta de GPU MediaTek, versión 1.13@5776728. Los cambios de Android para el compositor se basan en [AOSP goldfish-opengl](https://android.googlesource.com/device/generic/goldfish-opengl/+/18fceee4b92d0d5d11f6127eb97f20fdb09f20be), bajo Apache 2.0. El archivo GuestFrameComposer.cpp contiene cambios de BloodRose para el reproductor y la composición. Las fuentes nuevas del kernel y sus cambios se rigen por sus licencias de origen. Se conservan los avisos de sus autores.
