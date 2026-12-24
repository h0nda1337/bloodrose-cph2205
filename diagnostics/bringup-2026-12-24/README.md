# Laboratorio de GPU del 24 de diciembre

El perfil probado es [31q](physical-ui-gpu-31q/). El [informe de resultados](../../docs/laboratorio/GPU-kernel31/AVANCE.md) identifica las verificaciones en el CPH2205, en ARM64 virtual y en el procesador de la PC.

| Directorio | Uso |
|---|---|
| [DDK de la prueba 22](kernel-reference/mt6779-powervr-31/ddk-memory31-10/) | Integración con Linux 6.6.89, comprobaciones en VM y pruebas de Vulkan, Zink y EGL. |
| [Compositor 31q](physical-ui-gpu-31q/) | Servicio HWC3, biblioteca GLES, contrato de conservación de filas y observación de Android. |
| [Consulta de memoria](graphics-ahb-31-01/) y [control de formatos](graphics-ahb-formats-31/) | Casos sintéticos y consulta con el cargador Vulkan de ColorOS. |
| [Historial](history/) | Diferencias de fuentes en sentido inverso para recuperar las revisiones anteriores. |
| [Trabajo en curso](experimental/) | Parche incompleto separado del último perfil probado. |

Para revisar el historial de HWC, partir de una copia de `physical-ui-gpu-31q` fuera del repositorio y aplicar `31q-to-31p.patch` con `git -c core.autocrlf=false apply` desde esa copia. Continuar en orden descendente con las letras del nombre. Para el DDK, partir de `ddk-memory31-10` y comenzar por `10-to-09.patch`. Se conservan aparte los controles de 31l, 31n y 31o que usa el comparador de 31q.

## Alcance de la reproducción

La publicación conserva fuentes, recetas y resultados agregados. No contiene paquetes instalables ni scripts de flasheo del laboratorio privado. Las recetas de ARM64 requieren los insumos originales compatibles, herramientas y dependencias externas. Las rutas relativas del laboratorio conservan la estructura local para combinar esta entrega con las fuentes de diciembre anteriores. Los informes con referencia a archivos privados explican la comprobación realizada en la máquina de desarrollo.

La comprobación pública de integridad se ejecuta en la raíz con `python3 -B tools/verify_publication.py`. El archivo [verification.json](../../docs/laboratorio/GPU-kernel31/verification.json) conserva resultados tanto positivos como negativos. El aumento de cuadros en HWC3 no acredita aceleración en HWUI ni un escritorio estable.
