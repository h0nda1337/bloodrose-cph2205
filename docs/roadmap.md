# Objetivo y trabajo pendiente

El objetivo es un port Motorola Android 14 completo y funcional al CPH2205, con las adaptaciones de kernel necesarias y sin perder el arranque normal del ColorOS original.

1. Integrar alimentación MT6360 activa, manejo de errores y GPIO/IRQ reales. Mantener los dos raíles y secuencias demostrables; no inventar el cableado VIN.
2. Integrar y probar microSD: pinctrl, recursos del controlador, selección de voltaje, comandos, datos, fallos y gestión de energía. MMC02 aún es offline.
3. Validar el arranque de Motorola con cinco volúmenes en RAM en el Oppo. El arranque integrado funciona en QEMU. El primer ensayo físico se detuvo antes de USB CDC; queda aislar la validación inicial del panel y la capacidad de rootfs.
4. Preparar el entorno Android: montajes, APEX/VNDK31, init, SELinux, metadata VINTF y servicios vendor. Los 88 HAL pendientes siguen abiertos.
5. Mostrar la animación Motorola en el panel físico. La VM ya la presentó con EGL por software y simpledrm a 1080 × 2400. La aceleración gráfica en hardware sigue pendiente.
6. Lograr un arranque repetible del framework y la interfaz Motorola. El primer bloqueo posterior a la animación en QEMU está en el mapa de brillo vacío que recibe SystemServer.
7. Validar pantalla, táctil, almacenamiento, gráficos, audio, conectividad, cámaras, sensores, suspensión, energía y recuperación ante fallos. Registrar cualquier limitación material con pruebas reales.

Se conserva la línea experimental ACK 6.6. La comparación stock 4.19 evalúa si reutilizar controladores existentes reduce bloqueos de ABI; todavía es análisis y no modifica la evidencia física de ACK.

No se asignan porcentajes medidos ni fechas de lanzamiento: las dependencias de hardware y vendor siguen abiertas.

## Después de completar el port

Crear un asistente que pida únicamente la ruta del ZIP del firmware Motorola compatible. El asistente verificará el ZIP, aplicará la receta de BloodRose y generará en la computadora del usuario un paquete listo para flashear en el OPPO Reno5 Lite CPH2205.

El firmware de Motorola y el paquete generado quedarán en la computadora del usuario. En GitHub se publicarán el asistente, los parches y la receta de generación.
