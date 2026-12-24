# Trabajo pendiente de BloodRose

El objetivo es un port de Motorola Android 14 para el OPPO Reno5 Lite CPH2205 que permita usar el teléfono y conservar el arranque normal de ColorOS. El [informe de diciembre](phone-2026-12-21.md) documenta los resultados en el panel. El último perfil de Android probado es [#31q](laboratorio/GPU-kernel31/GLES-31i.md).

## Confirmado en el dispositivo

- Arranque del kernel 6.6.89 #31 desde recovery, pantalla de 1080 × 2400 y carga de los cinco volúmenes en RAM.
- Bienvenida de Motorola con la paleta de BloodRose, entrada táctil repetida y desplazamiento de la lista de idiomas.
- Lectura del título, instrucciones e ilustración en el paso de la SIM y avance a la pantalla siguiente.
- [Identificación física de la GPU PowerVR](powervr-2026-12-21.md) y retorno de los dominios de alimentación a su estado inicial.
- Inicio del firmware, registro DRM y controles físicos de Vulkan, Mesa y EGL. Cuatro mediciones con actividad y capa visibles acreditan composición de la interfaz por la PowerVR.
- Las filas conservadas dieron una imagen limpia en la última prueba. Los indicadores de búfer externo de ColorOS presentan [una discrepancia](laboratorio/GPU-kernel31/AHB-31.md).

## Próximas comprobaciones

1. Medir el trabajo de CPU antes y después del dibujo. El [experimento #31r](../diagnostics/bringup-2026-12-24/experimental/) sólo contiene una parte de la lógica que usa las regiones modificadas. Faltan integración, compilación, comparación de píxeles y validación en el panel.
2. Comprobar la compatibilidad de intercambio de búferes con una imagen sintética, la sincronización y el renderizador de HWUI dentro del proceso de la aplicación. Mantener una ruta de reserva comprobada.
3. Capturar el estado del asistente al salir de navegación, comprobar la ventana enfocada y el lanzamiento de HOME. Corregir el contraste de navegación y correo. La causa de la pantalla negra permanece abierta.
4. Medir la cadencia desde el primer fotograma y la latencia de entrada. Investigar las lecturas fallidas del FT3518 y verificar la estabilidad durante sesiones largas.
5. Validar almacenamiento, microSD, recursos de MT6360 y control de alimentación con evidencia de la placa. La sesión actual usa datos temporales.
6. Completar servicios de fabricante y pruebas físicas de audio, telefonía, Wi-Fi, Bluetooth, cámaras, sensores, batería, carga y suspensión. Mantener separados los resultados en VM y en hardware.
7. Comprobar el arranque repetido, la recuperación ante fallos y la conservación del arranque original. Documentar la compatibilidad por versión de firmware.

## Después de completar el port

Crear un asistente que pida únicamente la ruta del ZIP del firmware Motorola compatible. El asistente verificará el ZIP, aplicará la receta de BloodRose y generará en la computadora del usuario un paquete listo para flashear en el OPPO Reno5 Lite CPH2205.

El firmware de Motorola y el paquete generado quedarán en la computadora del usuario. En GitHub se publicarán el asistente, los parches y la receta de generación.
