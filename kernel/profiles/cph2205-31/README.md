# Kernel #31 del OPPO Reno5 Lite

Esta receta describe las **fuentes de Linux 6.6.89 usadas para el asistente táctil**. Se parte de una copia limpia de [Android Common Kernel](https://android.googlesource.com/kernel/common/+/ebbf6177d5ae521e9902af2816ef56ff366bccfa) en `ebbf6177d5ae521e9902af2816ef56ff366bccfa`. La receta es independiente de la serie histórica del kernel #8.

| Paso | Contenido | Árbol Git esperado |
| --- | --- | --- |
| [0001](0001-ack-to-base.patch) | Adaptaciones MT6779, CPH2205 y base compartida de la compilación incremental | `33cfe67a37fee98da211a6e4c0ee45464ffdd37a` |
| [0002](0002-screen-i2c-input.patch) | simpledrm, transporte I²C, FT3518, enlace de touchscreen y observación evdev | `456517fb687353d0417ad39808d91cf3f94e6f9b` |

El primer hash es el del árbol de trabajo usado como base por la compilación incremental. El segundo identifica la composición de esa base con las cinco fuentes efectivas de #31. La publicación se comprobó reproduciendo ambos parches en un índice temporal y cotejando los cinco archivos con el recibo de compilación.

## Verificar las fuentes

En un checkout limpio de ACK situado en el commit anterior, define `PROFILE` con la ruta absoluta a esta carpeta. La siguiente comprobación sólo escribe en un índice temporal y en la base de objetos de ese checkout. No cambia su directorio de trabajo.

```sh
set -eu
test -n "${PROFILE:?Indica la carpeta cph2205-31}"
test "$(git rev-parse HEAD)" = ebbf6177d5ae521e9902af2816ef56ff366bccfa
idx="$(mktemp -d)"
trap 'rm -f "$idx/index" "$idx/index.lock" && rmdir "$idx"' EXIT
export GIT_INDEX_FILE="$idx/index"
git read-tree HEAD
git apply --cached "$PROFILE/0001-ack-to-base.patch"
test "$(git write-tree)" = 33cfe67a37fee98da211a6e4c0ee45464ffdd37a
git apply --cached "$PROFILE/0002-screen-i2c-input.patch"
test "$(git write-tree)" = 456517fb687353d0417ad39808d91cf3f94e6f9b
```

La [configuración](cph2205-31.config) es la del perfil ARM64. El [manifiesto](profile.json) registra los hashes SHA-256 del archivo de configuración, los parches, las cinco fuentes y la Image de referencia. El enlace de laboratorio usó LLVM 19.1.7. No se recompiló el kernel durante la publicación ni se afirma que una recompilación produzca una imagen idéntica.

Se excluyen las claves de firma, la imagen de arranque, el DTB, los DTBO, las bibliotecas del fabricante y las dependencias privadas de recovery. Las fuentes de los diagnósticos externos de [PowerVR](../../../diagnostics/bringup-2026-12-21/kernel-reference/mt6779-powervr-31/) se distribuyen por separado. La versión #31g de Android usa composición por software.

[Resultados en el panel](../../../docs/phone-2026-12-21.md) · [Licencias](../../NOTICE.md)
