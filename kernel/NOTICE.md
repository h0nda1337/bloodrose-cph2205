# Procedencia y licencias

La serie modifica Android Common Kernel, commit `ebbf6177d5ae521e9902af2816ef56ff366bccfa`, obtenido de [android.googlesource.com/kernel/common](https://android.googlesource.com/kernel/common). El bootstrap conserva sus archivos, copyrights, SPDX y licencias originales. La licencia del kernel y la excepción de syscall se encuentran en [LICENSES](../LICENSES/).

Los quince archivos de patch y `sources/drivers/video/fbdev/cph2205-lkfb.c` se publican byteidénticos a los usados para reconstruir el árbol probado. El archivo LKFB declara `GPL-2.0-only`. Los parches mantienen los avisos de los archivos de Linux de los que derivan; no se atribuye su autoría original a BloodRose.

El controlador RNG deriva del repositorio público `oppo-source/android_kernel_oppo_mt6779`, commit `235dfa346382bc864a73f37d2753cd491a072570`, y conserva su aviso Copyright2019 MediaTek y SPDX `GPL-2.0`. Otros cambios sobre controladores MediaTek/OPPO conservan los avisos de su fuente. Los scripts nuevos de este subárbol declaran `GPL-2.0-only`.

Los candidatos MMC/pinctrl son modificaciones de código Linux y conservan sus avisos. Los textos BSD-2-Clause, Apache-2.0 e ISC del directorio global LICENSES sirven para los componentes diagnósticos del repositorio que declaran esas licencias; no cambian la licencia de los parches del kernel ni la de cada cabecera original.

No se distribuyen fuentes extraídas de imágenes propietarias ni binarios de fabricante. Los nombres públicos de SoC/panel y las direcciones de registros necesarias para el driver no son identificadores individuales de un teléfono.
