# Fuente del kernel probado

Para reproducir las fuentes de la versión actual, sigue el [perfil #31](../kernel/profiles/cph2205-31/). Este documento conserva la receta del kernel #8.

La base pública es Android Common Kernel `ebbf6177d5ae521e9902af2816ef56ff366bccfa` (ACK6.6.89). Los quince parches de `kernel/series`, más el archivo LKFB instalado después del patch8, producen exactamente el árbol:

`f4b2e0e4e29b0c72a58e8dc1910190c12a354ca9`

`kernel/manifest.json` fija orden, tamaño, SHA256 y árboles intermedios. La configuración real de kernel8 es `kernel/configs/cph2205-kernel8.config`, SHA256:

`2438857340e88539b0cdbcf7ad7163008445a57d981bfc784c903b323446c1bd`

## Bootstrap y compilación

Usar Linux, Python3.9+, Git, make, bc, bison, flex, OpenSSL y cabeceras de desarrollo libelf/libssl. Se necesitan herramientas LLVM completas con Clang/LLD19.1.7 y pahole1.30. El texto del compilador usado fue `Debian clang version 19.1.7 (3+b1)`. Otro toolchain puede modificar la configuración; el script lo detecta y se detiene.

Usar un filesystem Linux con permisos y distinción de mayúsculas, con varios GiB libres. Los directorios de fuente y salida deben ser nuevos; no usar directamente NTFS/DrvFS.

```sh
python3 kernel/scripts/kernel.py bootstrap --source "$HOME/bloodrose-src"
python3 kernel/scripts/kernel.py build \
  --source "$HOME/bloodrose-src" \
  --output "$HOME/bloodrose-out" \
  --llvm-bin /usr/lib/llvm-19/bin --jobs 8
```

Bootstrap obtiene el commit del repositorio público, aplica la serie al índice, agrega LKFB y comprueba el árbol antes de materializarlo. `--cache /ruta/a/ACK.git` es opcional y sólo sustituye el transporte del mismo commit; no se necesitan repositorios privados, una cuenta, IP de LAN ni un filesystem con UUID concreto.

Build conserva la configuración exacta después de `olddefconfig`, fija versión8/usuario-host genéricos/timestamp y compila únicamente `Image`. Valida ARM64, IKCONFIG, banner y marcadores del perfil; genera su propio hash y reporte en la salida. Ningún comando opera el teléfono.

## Alcance reproducible

La serie se reconstruyó desde ACK en un GitDB/índice nuevos, usando la caché local sólo como lectura; produjo el árbol indicado sin recompilar el kernel. Los patches/config publicados son exactos. La receta de compilación pública no se ha ejecutado de nuevo de extremo a extremo.

No se promete una Image bitidéntica al ensayo: rutas de depuración, herramientas y el certificado de firma de módulos generado localmente pueden cambiar sus bytes. No se publica la clave privada del build original. El hash de referencia, sin distribuir ese binario, está en el manifiesto.

El paquete recovery ensayado también dependía de componentes F.72 locales, DTB/DTBO del dispositivo y payloads de diagnóstico. Esos blobs/imágenes no se incluyen ni se descargan por esta receta. Fuente/config exactos no equivalen a un paquete de arranque listo para otro teléfono.

## Estado y candidatos

Kernel8 arrancó en recovery; cinco lecturas nativas de MT6360 alimentaron una caché get-only para dos reguladores, sin control activo de energía/IRQ. ColorOS volvió a arrancar normalmente. Ajustes nominales/PG cacheados no son voltajes medidos. En este perfil MMC permanecía deshabilitado y aún no se alcanzaba la interfaz Android.

`kernel/candidates/` separa MMC02 y pinctrl del árbol probado. Faltan integración LLVM19, board/DT/pinctrl, política MFD activa, tarjeta física y validación completa. Las licencias y atribuciones se detallan en `kernel/NOTICE.md` y `LICENSES/`.
