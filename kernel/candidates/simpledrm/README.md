# Puente de pantalla para simpledrm

El parche permite construir el puente de entrega del framebuffer del CPH2205 con DRM simpledrm. El kernel #10 mostró físicamente el patrón de prueba por KMS y compartió un buffer de 16 KiB por DMA-BUF entre dos procesos. El código de partida y la revisión de procedencia del kernel están descritos en [la documentación del kernel](../../../docs/kernel-source.md).

Para reconstruir la configuración exacta, copia [`cph2205-kernel8.config`](../../configs/cph2205-kernel8.config) a `.config` y aplica el delta independiente del [kernel #10](../../configs/cph2205-kernel10-from8.patch) o [#11](../../configs/cph2205-kernel11-from8.patch) con `git -c core.autocrlf=false apply --no-index`. Se comprobó la reconstrucción byte por byte de ambos. El #12 usa la configuración #11 con [`CONFIG_FS_VERITY_BUILTIN_SIGNATURES=y`](../../configs/cph2205-kernel12-fsverity.fragment) y pasó la prueba de restricción del keyring en la VM ARM64.
