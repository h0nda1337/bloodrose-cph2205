# Diagnósticos de BloodRose

Estas son copias públicas de las fuentes de diagnóstico y sus pruebas. Se retiró la identidad privada del teléfono y se añadió una configuración local obligatoria. Los originales privados congelados se conservaron: `diagnostics/source-lineage.json` distingue sus hashes de los de las copias públicas. La copia pública adaptada todavía no se ha ejecutado en el teléfono.

El diagnóstico físico del kernel 8 registró dos proveedores MT6360, cinco lecturas del probe nativo y ninguna transacción I2C del lector de sysfs. Después se comprobó el arranque normal de ColorOS. Eso demuestra esa observación concreta; todavía no demuestra un arranque de Android Motorola ni una interfaz gráfica funcional. El trabajo MMC se documenta por separado como candidato local.

## Fuentes incluidas

| Ruta | Función y límites |
| --- | --- |
| `diagnostics/probe-source-v4-mt6360-observe/` | PID1, captura acotada y parser estricto del perfil kernel 8. Conserva los cuatro programas originales y la repetición de `linker --help` después de RNG. |
| `diagnostics/probe-source/`, `probe-source-v2/` | Dependencias de framing, recepción y empaquetado. |
| `diagnostics/reference-uefi/scripts/` | Helpers BSD de Android v2/newc/AVB; operan sobre archivos locales. |
| `diagnostics/helpers/identity/` | Diagnóstico histórico de una lectura fija de identidad PMU. |
| `diagnostics/helpers/crc/` | Identidad PMU más cuatro lecturas LDO fijas y comprobación CRC-8; sin escaneo ni escrituras de valores. |
| `diagnostics/helpers/observe/` | Lector del snapshot nativo almacenado durante probe. No realiza I2C ni cambia reguladores. Sus valores nominales y PG son muestras almacenadas, no mediciones eléctricas. |
| `diagnostics/helpers/bpf/` | Crea/cierra un mapa ARRAY y carga/cierra SCHED_ACT sin adjuntar ni ejecutar programas. |
| `diagnostics/helpers/hmi/` | Cliente Bionic de identidad HMI. No llama `module.open`, alloc/lock/unlock/post ni framebuffer/ioctl. No está integrado en el PID1 del kernel 8. |
| `diagnostics/history/` | Fuente anterior del collector para comprobar que el cambio del cuarto helper fue acotado. |

HMI utiliza un ABI LP64 común de `hw_module_t`, con sus fuentes AOSP y avisos Apache conservados. Sus nueve dependencias se describen mediante nombres, tamaños y hashes; sus ELFs no se distribuyen. `dlopen`, `dlclose`, inicializadores y salida del proceso pueden ejecutar código y asignar memoria antes o después de las comprobaciones del cliente. Las comprobaciones `dladdr` y de nombres no son un aislamiento de syscalls ni una validación completa de PHDR en ejecución. Cargar HMI no demuestra que funcionen gralloc, HWC, renderer o SurfaceFlinger.

## Identidad privada obligatoria

No se distribuye ningún serial operativo. Cree fuera de los archivos públicos un JSON privado conforme a `diagnostics/identity-schema.json`, con modelo `CPH2205`, el serial exacto verificado localmente y `host_test_only: false`. No se aceptan comodines, valores vacíos, claves duplicadas ni otro modelo.

```sh
export BLOODROSE_IDENTITY_CONFIG="$PWD/private/lab-identity.json"
python3 tools/configure_identity.py --config "$BLOODROSE_IDENTITY_CONFIG" --output-dir private/generated
```

El header generado se incluye únicamente al compilar localmente. Sin él, los C que contienen la guarda de identidad no compilan. Las herramientas Python no tienen un serial alternativo. Las guardas originales de modelo, identidad exacta, batería, frescura, PID1, kernel y tiempo monotónico se mantienen.

La opción `--host-tests-only` del generador crea una fixture explícita. Los receptores y empaquetadores la rechazan; su header produce un error al compilar para ARM/Android. Esa fixture sirve para pruebas locales y no autoriza un teléfono. No guarde configuración, headers, binarios ni capturas en Git.

## Pruebas públicas

En Linux con Python 3 y GCC:

```sh
python3 tools/test_public_contracts.py
python3 tools/test_diagnostics_host.py
```

El primer comando comprueba identidad, framing sintético, campos cached y conservación de los programas del collector. El segundo compila las funciones C reales con APIs de filesystem/loader/syscalls simuladas: 27 casos de identity, 49 de CRC, 53 de sysfs y 26 de HMI, más nueve vectores SHA-256. Para HMI sustituye sólo la tabla de identidades de archivos de la unidad de prueba por nueve archivos sintéticos que no son ELFs. También comprueba sintaxis de PID1/BPF y que la fixture no compile para ARM. No ejecuta el PID1, el BPF real ni ningún ELF Android; no accede a USB, I2C, ADB o SSH. Todos los ejecutables y archivos generados quedan en un directorio temporal.

## Compilación local y entradas excluidas

`tools/build_diagnostics.py` compila una fuente a un directorio privado nuevo y nunca crea ni escribe una imagen de partición. Los helpers estáticos requieren un ejecutable Zig explícito. HMI requiere Clang/LLD explícitos y el sysroot oficial NDK r27/API31; el script comprueba los cuatro CRT/link stubs revisados. No usa musl para HMI. Los stubs NDK son entradas de enlace, nunca bibliotecas de ejecución.

```sh
python3 tools/build_diagnostics.py observe --identity private/lab-identity.json --output-dir private/build-observe --zig /ruta/local/zig
```

La procedencia NDK revisada es [r27, commit 77eba0d553f8f58557f99fa98f327eb5f46e0c8c](https://android.googlesource.com/toolchain/prebuilts/ndk/r27/+/77eba0d553f8f58557f99fa98f327eb5f46e0c8c). La adquisición y verificación local del sysroot y las bibliotecas Bionic corresponden al usuario; no hay descargas o extracción de firmware automáticas en estas herramientas.

El empaquetador histórico conserva los hashes estrictos del kernel 8, DT04, helpers, reportes e inputs revisados. No se incluyeron Image/config exportados, reportes privados, stock recovery, plantilla recovery, DTB/DTBO, payload Motorola ni binarios ligados a identidad. Sin esos archivos exactos falla cerrado. Sus rutas predeterminadas describen el workspace histórico; las entradas deben aportarse localmente y mediante sus argumentos explícitos. Compilar una fuente pública adaptada no actualiza esos pins ni autoriza usarla en el teléfono: requiere nueva revisión y comprobación de los artefactos concretos. Las pruebas privadas históricas que dependían de frames físicos o blobs no se presentan como pruebas públicas reproducibles.

No se incluyen scripts de autenticación, SSH, ADB, Fastboot ni flasheo. Las utilidades de captura acceden únicamente al gadget de diagnóstico fijado, exigen identidad de producción y guardan observaciones en un directorio privado nuevo; requieren `pyserial` instalado localmente. La inspección offline de archivos usa sólo la biblioteca estándar de Python.

`tools/inspect_elf_closure.py --candidate <directorio-local> --output <reporte-nuevo>` permite repetir la inspección estática de símbolos, versiones, dependencias e inicializadores sobre entradas locales. No ejecuta los ELFs. La resolución estática no prueba el orden real del namespace ni la compatibilidad de los métodos del HAL.

## Licencias

Se conservaron los avisos BSD-2-Clause del proyecto y de los helpers derivados. Los headers AOSP/ABI HMI conservan Apache-2.0. La referencia CRC-8 conserva la licencia ISC y el copyright Broadcom de 2011. El kernel y sus parches mantienen sus licencias de origen en su propio directorio. Las licencias del NDK y de entradas externas no se sustituyen por la licencia del proyecto.
