# Objetivo y trabajo pendiente

El objetivo es un port Motorola Android 14 completo y funcional al CPH2205, con las adaptaciones de kernel necesarias y sin perder el arranque normal del ColorOS original.

1. Integrar alimentación MT6360 activa, manejo de errores y GPIO/IRQ reales. Mantener los dos raíles y secuencias demostrables; no inventar el cableado VIN.
2. Integrar y probar microSD: pinctrl, recursos del controlador, selección de voltaje, comandos, datos, fallos y gestión de energía. MMC02 aún es offline.
3. Resolver almacenamiento para el sistema de prueba. RAM/USB es una alternativa en investigación, con presupuesto de memoria y transporte todavía por validar.
4. Preparar el entorno Android: montajes, APEX/VNDK31, init, SELinux, metadata VINTF y servicios vendor. Los 88 HAL pendientes siguen abiertos.
5. Verificar una ruta gráfica real: carga de HAL, buffers, EGL/Vulkan/composición y presentación física. Un cliente HMI o un framebuffer de diagnóstico no satisfacen esta meta.
6. Lograr arranque repetible del framework y la interfaz Motorola.
7. Validar pantalla, táctil, almacenamiento, gráficos, audio, conectividad, cámaras, sensores, suspensión, energía y recuperación ante fallos. Registrar cualquier limitación material con pruebas reales.

Se conserva la línea experimental ACK 6.6. La comparación stock 4.19 evalúa si reutilizar controladores existentes reduce bloqueos de ABI; todavía es análisis y no modifica la evidencia física de ACK.

No se asignan porcentajes medidos ni fechas de lanzamiento: las dependencias de hardware y vendor siguen abiertas.
