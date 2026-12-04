# Arranque del sistema Motorola Android 14

**Corte del 4 de diciembre de 2026.** BloodRose ejecutó el framework de Motorola hasta `SystemServer` y el inicio de Activity Manager en una VM ARM64 con SELinux en enforcing. La interfaz de Android y el arranque del port en el Oppo siguen pendientes.

## Hitos verificados

| Etapa | Resultado |
| --- | --- |
| `init`, Binder y APEX | El `init` original inició el administrador Binder y activó 36 APEX con `system` y `system_ext` en modo de solo lectura. Los servicios originales generaron el classpath de Android y la configuración del linker. |
| ART | Una clase DEX de prueba se ejecutó con ART de Motorola y devolvió el valor esperado en dos pruebas con los mismos insumos. |
| fs-verity | En el kernel experimental #12, el binario original `fsverity_init --lock` salió con código 0. La traza del kernel confirmó el retorno 0 de `keyctl_restrict_keyring`. La firma de `odsign` sigue pendiente. |
| Zygote | Tras aplicar el límite de prioridad del firmware, el proceso llegó a Java. En la VM sin GPU se usó el ajuste original de precarga para prescindir de EGL. Zygote precargó 17.306 clases, abrió su socket y creó `system_server`. |
| `SystemServer` | Al preparar en RAM los montajes de almacenamiento originales, el proceso llegó a su entrada Java y ejecutó el arranque de Activity Manager. En esa prueba, el watchdog se abortó al solicitar el administrador HIDL ausente. |
| HIDL | Una ejecución posterior registró `hwservicemanager` como administrador de contexto de Hardware Binder, con retorno 0, y alcanzó su propiedad de disponibilidad. SystemServer volvió a Activity Manager; un watchdog del proceso envió SIGKILL más tarde. La comprobación independiente del cliente HIDL quedó pendiente por un error de sintaxis del RC de laboratorio. El RC corregido pasó la validación del tokenizer. |

## ABI de 32 bits

La auditoría estática del ejecutable secundario de zygote y sus dependencias encontró **220 ELF ARM32**. Cada dependencia `DT_NEEDED` tuvo un proveedor en `system`, `system_ext` o los APEX analizados. El bytecode de Motorola confirmó que `SystemServer` espera el socket secundario cuando las listas de ABI difieren. En la VM se observó ese tiempo de espera y luego la entrada a Java. Quedan pendientes la carga efectiva en el linker, la ejecución de zygote ARM32 y su conexión con el framework.

## Pendientes

La inicialización completa de `SystemServer`, la integración de Keymaster y la firma de `odsign`, y la ruta gráfica con EGL y un compositor operativo siguen pendientes. En el Oppo se requiere validar el arranque del sistema desde recovery y probar pantalla, táctil, almacenamiento, gráficos, audio, conectividad, cámaras, sensores y gestión de energía. El último ensayo físico documentado confirmó el regreso a ColorOS F.72.

## Identificadores SHA-256 de la evidencia local

| Evidencia | SHA-256 |
| --- | --- |
| Comprobación de fs-verity en la VM | `3e28d57ebcad141fe7472a39cb39b3f0832ce7700935ae7f9ac7a9c5ad0e4c5f` |
| Zygote sin GPU y creación de `system_server` | `db51e4effd322db348e49c5b1ef719dfda3861dd26b7284c602322171ff35a85` |
| Montaje RAM y arranque Java de `SystemServer` | `38f8979e93b7a6aaaee45aaad4d3042f61a6d402c4c274c72111d1256ddc2427` |
| Registro del administrador HIDL y seguimiento de SystemServer | `9ec5179a0eb0769a406799532551d3237d1519c06e6b427f6c065f98381e9477` |
| Inventario de dependencias de zygote ARM32 | `34a990461d97928e1331ce92956800cc41eaee6842067c529364ac69e118601b` |
