# Cómo reproducir el primer dibujo de la GM9446

> Este registro describe el laboratorio original. Las recetas que usan capturas, volúmenes, herramientas o rutas privadas requieren esos archivos locales. Para comprobar la copia pública, consulta [las instrucciones del repositorio](../../../proof/README.md).

El control de referencia es el **probe-19** del 23 de diciembre de 2026. Usa Linux 6.6.89, compilación 31 para CPH2205, y el DDK PowerVR 1.13, revisión 5776728. La carga física combinó código del proyecto y el proveedor Vulkan de ColorOS F.72 con su firmware. El módulo de kernel se construyó aquí. El proveedor y el firmware siguen siendo necesarios.

## Verificación local sin teléfono

Desde la carpeta de este documento en PowerShell, comprueba los registros de Windows y, en un segundo proceso, las fuentes y las compilaciones de WSL.

```powershell
python -B .\verificar.py
wsl.exe -d BloodRose-Ubuntu-24.04 -u bloodrose -- python3 -B ./reconstruir.py
```

El primer comando usa la estructura local completa en `work/bloodrose`. El segundo usa los árboles y el compilador guardados en WSL. No requieren red, un teléfono conectado ni una clave de firma. El segundo crea una carpeta temporal, reconstruye la selección de fuentes, verifica los resultados de QEMU y compara el módulo de referencia con la recompilación local `ddk-91`. Para compilar otra copia completamente nueva se puede pasar un número libre del 92 al 99 a `--compilar`. El 92 ya se usó en la comprobación de este procedimiento.

```powershell
wsl.exe -d BloodRose-Ubuntu-24.04 -u bloodrose -- python3 -B ./reconstruir.py --compilar 93
```

El [programa de comparación](reconstruir.py) se detiene si el directorio elegido ya existe. Deja un módulo local sin firmar para comparar. No prepara imágenes de arranque. Los módulos instrumentados exclusivamente para las tablas de QEMU deben quedarse en la VM.

## Qué identifica al experimento

Las rutas de Windows son relativas a `work/bloodrose/kernel-reference/mt6779-powervr-31`. En WSL la raíz de trabajo es `/opt/bloodrose/build/mt6779-pvr-31`.

| Artefacto | Referencia SHA-256 |
| --- | --- |
| Image de la compilación 31 | `7afdddeff0f14502d0bbde72d0d69a5df169c50d44535ff62506b27f9a76ab1e` |
| Selección de fuentes `private/mm-generation-02/inputs.json` | `f454b5fe336bc04b4c6c66a95fdbc90d40ee6f57c5067f93edad7c10c130e7ba` |
| WSL `ddk-12/driver.json` | `a7505bdd6c7f50c76a81f5529a8e5a299baef34ea6b9e03909df8b654f46fb55` |
| Sección `.text` original | `78ddbd83a15e2739413cee0a730d8c982f3137d17a96f22a27f6d1f09e3744bd` |
| Módulo sin símbolos de depuración antes de firmar | `0b8814ce1bfc79ed8ab03094431ebb856af0d65e21e29b246ac0197badd27899` |
| Módulo firmado usado en las pruebas físicas desde el 19 | `95d7c53979b71bad89610abfb7cc69a87d145efeffad8f1c2c3f9718337ef892` |
| Paquete del 19, `private/probe-19/build.json` | `7bb1a1e3e0e6d252f71e73d9ee07341da3be39aed64168d2616055f4665f8ea4` |
| Registro físico del 19, `private/proof-probe19/verified.json` | `a8786d079a2db56c74259e98ef563fd44fbdd334487112d3f39ff82a168e133d` |

## Fuentes, compilación y alcance

1. `ddk-memory31-07/build_driver.py` parte de la revisión de [OPPO](https://github.com/oppo-source/android_kernel_oppo_mt6779/tree/235dfa346382bc864a73f37d2753cd491a072570/drivers/gpu/mediatek/gpu_rgx/m1.13ED5776728). Se aplica `lorne-6.6-fw.patch` a una copia. Se mantienen las definiciones de placa, energía y GPU del CPH2205.
2. El perfil de memoria 0–45 y renderizado 0–15 procede de la [revisión compatible](https://github.com/wojtekojtek/android_kernel_samsung_a13ve_1/tree/25162927ed20ef5092eeb3efcca9efcb95976075/drivers/gpu/mediatek/gpu_rgx/m1.13ED5776728). El manifiesto fija identificadores de Git para cada fuente, huellas previas y posteriores y las otras dos revisiones contrastadas. Los 56 archivos se reproducen desde `upstream` y `mm-reference-03/src` en WSL. Cinco requieren fusionar cambios de ambas ramas en `process_stats.c`, `osfunc.c`, `physmem_dmabuf.c`, `physmem_osmem_linux.c` y `pmr_os.c`.
3. Se aplican las adaptaciones locales de tablas, mapeos CPU y contadores. El método de compilación usa Clang 19.1.7, Kbuild para ARM64, el árbol local de la compilación 31, KCFI y sus versiones de símbolos. Se verifica que la configuración se corresponda con el BVNC `24.50.208.504` y la sincronización nativa.
4. La VM verificó siete escenarios de registro y de placa, las tablas en máquinas de 2, 4 y 8 CPU y el entorno de usuario con paquete íntegro, ausente y alterado. Las pruebas de tablas instrumentadas y las pruebas del módulo de producción tienen huellas separadas.
5. El ejecutable ARM64 `br_vk` de `vulkan/hal-03` abre el proveedor de F.72 en RAM. Los shaders de `quad.vert` y `rose.frag` producen dos cuadros de 128 × 96. El proceso compara los píxeles y comprueba el cambio entre cuadros. La prueba física acaba con dos envíos TA/3D y 24 576 píxeles correctos. El informe de USB se enlaza con el paquete exacto y el retorno a ColorOS.

Al recompilar en `ddk-90` coincidió el código principal. Las rutas literales variaban. Con `-ffile-prefix-map`, en `ddk-91` y `ddk-92` coincidieron los 611 636 bytes de `.text`, `.init.text` y `.exit.text`, las secciones de datos y las reubicaciones, además de los CRC de las 269 importaciones. Los módulos completos tienen huellas diferentes. En las copias sin depuración variaron el identificador de compilación y dos símbolos locales de datos `$d` que no intervienen en las reubicaciones. El verificador comprueba esas diferencias. Las 37 advertencias del compilador se repitieron, 31 de asignación sin uso y 6 de caída implícita al siguiente caso.

## Punto de partida para futuras pruebas

Conserva el 19 como control independiente de Vulkan. Es posible variar sólo el cliente que se ejecuta en RAM y comparar los contadores antes y después. Una prueba de Mesa debe demostrar que crea trabajo adicional y valida su propia salida. La presentación de un escritorio necesita, además, comprobar EGL, almacenamiento compartido de superficies, sincronización y la ruta de composición de Android. No des por probado el panel del port a partir de este control.

Los archivos privados de F.72 y los registros de la prueba permanecen locales. Los identificadores de compilación permiten compararlos sin distribuir esos archivos. El [historial de resultados](AVANCE.md) distingue cada entorno.
