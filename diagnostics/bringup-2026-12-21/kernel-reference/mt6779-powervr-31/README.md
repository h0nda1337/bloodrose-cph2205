# Laboratorio PowerVR del kernel #31

La [bitácora de pruebas](../../../../docs/powervr-2026-12-21.md) contiene el resultado por ensayo. La [base pública de OPPO](https://github.com/oppo-source/android_kernel_oppo_mt6779/tree/235dfa346382bc864a73f37d2753cd491a072570/drivers/gpu/mediatek/gpu_rgx/m1.13ED5776728) identifica la versión 1.13@5776728. La GPU respondió con BVNC 24.50.208.504.

- [survey](survey/) contiene el diagnóstico pasivo de recursos de la placa.
- [power](power/) agrupa la lectura del identificador, la secuencia de dominios y las pruebas con registros simulados.
- [ddk](ddk/) contiene los cambios aplicados al preparar el controlador, el código de diagnóstico y los controles en ARM virtual. `lorne-6.6-ccf.patch` y `lorne-6.6-fw.patch` son alternativas sobre la misma base. La receta de `probe-03` usa el segundo.
- [ddk-tables](ddk-tables/) conserva aparte el trabajo posterior al último diagnóstico. El borrador no participó en las pruebas registradas.
- [vulkan](vulkan/) incluye fuentes de shaders, un comparador de píxeles y el resultado de referencia en la PC. Falta la ejecución sobre PowerVR.

Los módulos compilados y firmados, las claves, el firmware, las bibliotecas y los binarios de shaders de fabricante quedan fuera del repositorio. Las rutas y comprobantes de la máquina de compilación son requisitos de laboratorio. Las recetas no incluyen un instalador para el teléfono.
