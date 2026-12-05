# Arranque gráfico de BloodRose y recovery en RAM

Código y material de análisis de las pruebas de QEMU AArch64 del 5 de diciembre de 2026. El launcher físico sigue pendiente. Los resultados de ejecución están en el resumen de progreso y los comprobantes públicos del repositorio.

## Compositor y asignador

En el árbol AOSP de `device/generic/goldfish-opengl` del build Cuttlefish 17088453, aplica en orden los parches `0001`, `0002`, `0003`, `0004` y `0007` bajo `graphics/patches/`. El commit base es `18fceee4b92d0d5d11f6127eb97f20fdb09f20be`. `0007` parte directamente de `0004`. [Árbol base de AOSP](https://android.googlesource.com/device/generic/goldfish-opengl/+/18fceee4b92d0d5d11f6127eb97f20fdb09f20be)

El parche `minigbm-android14-simpledrm.patch` corresponde al árbol independiente de minigbm en `ca0262983e6b5fb13aa14fe30c988f234418fc50`. La compilación original usó cabeceras AOSP del mismo build, Clang/LLD 19.1.1, un sysroot local de NDK r27 y bibliotecas de Cuttlefish para el enlace. [Árbol base de minigbm](https://android.googlesource.com/platform/external/minigbm/+/ca0262983e6b5fb13aa14fe30c988f234418fc50)

El ajuste de paleta opera en el búfer XRGB privado después de la copia y de concluir la sincronización de lectura del origen. Comprueba la geometría, los márgenes negros y la huella RGB del fotograma antes de intercambiar rojo y azul. El parche contiene identificadores SHA-256 de fotogramas y código fuente.

## Comparación de capturas

Los verificadores requieren Python 3.10 o posterior, `libpng16.so.16`, capturas P6 PPM y el log de una VM local. El código usa la imagen EROFS local `motorola-bootanimation-media-01/motorola-bootanimation-media.erofs.img`, lee el ZIP de su extensión verificada y exige el SHA-256 `c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085`. Coloca esa imagen aportada localmente junto a `verify_scanout.py`.

Para comparar fotogramas y correlacionar los PID anidados del candidato de recovery, ejecuta el verificador sobre el directorio local de la VM concluida. El directorio debe contener `prepared.json`, `guest-console.log` y capturas `bootanimation-*.ppm`. El observador lee esos archivos y, si la comprobación pasa, crea `namespace-rgb.json` sin reemplazar registros anteriores.

```sh
python3 recovery-volume-bundle-01/handoff/ram14/verify_nested_rgb.py --candidate /ruta/local/al/candidato
```

`simpledrm-vm-panel-01/verify_animation.py` verifica el arranque gráfico de la VM sin los PID anidados y acepta `--bloodrose-color`. `generate_palette_frame_hashes.py` regenera la tabla de identificadores de los 102 fotogramas a partir de la misma entrada local.

## Fuentes del handoff virtual

`recovery-volume-bundle-01/` conserva las piezas del montaje temporal, lectura EROFS, supervisión y transición SELinux para estudiar la ruta con el kernel #14. Compilar ese guest requiere el UAPI Binder del kernel, los encabezados locales generados `volume_pins.h` y `bootstrap_assets.generated.h`, la política local de Cuttlefish/Motorola usada en el laboratorio y los cinco volúmenes EROFS fijados por el candidato. El módulo `volumes.py` describe el formato de sus verificaciones y los pines iniciales. El overlay gráfico exacto del candidato 09 se identifica por hash en el comprobante de integración.
