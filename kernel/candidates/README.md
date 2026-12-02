# Candidatos sin activar

Estos parches están fuera de `kernel/series` y no se aplican durante bootstrap/build.

| Candidato | Evidencia disponible | Pendiente |
|---|---|---|
| MMC02 | 226 casos host ASan/UBSan; objeto AArch64 con Clang18; presupuesto IRQ y carrera de clock-gate corregidos | Integración completa LLVM19, tarjeta real, board/DT/pinctrl, política MFD activa, energía, shutdown e IOMMU |
| Pinctrl MSDC1 | Aplicación offline; tres objetos AArch64; selección de pads normales | Integración y prueba física; no valida bias, drive, clocks ni alimentación |

Ambos se aplicaron **por separado** sobre el árbol kernel8 en un GitDB/índice de auditoría. Los manifiestos indican el árbol resultante de cada alternativa. No se ha probado aquí su combinación ni se ha activado MMC en el teléfono. El kernel8 probado conserva `CONFIG_MMC_MTK=n`.

La configuración y el DT apropiados para una integración futura necesitan revisión independiente; aplicar estos parches no constituye una receta para flashear.
