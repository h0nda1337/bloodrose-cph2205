# Trabajo pendiente de BloodRose

El objetivo es un port de Motorola Android 14 para el OPPO Reno5 Lite CPH2205 que permita usar el teléfono y conservar el arranque normal de ColorOS. El [informe de diciembre](phone-2026-12-21.md) documenta los resultados en el panel. El último perfil de Android probado es #31g.

## Confirmado en el dispositivo

- Arranque del kernel 6.6.89 #31 desde recovery, pantalla de 1080 × 2400 y carga de los cinco volúmenes en RAM.
- Bienvenida de Motorola con la paleta de BloodRose, entrada táctil repetida y desplazamiento de la lista de idiomas.
- Lectura del título, instrucciones e ilustración en el paso de la SIM y avance a la pantalla siguiente.
- [Identificación física de la GPU PowerVR](powervr-2026-12-21.md) y retorno de los dominios de alimentación a su estado inicial.

## Próximas comprobaciones

1. Validar en un entorno aislado las tablas de tamaño variable del controlador. El borrador está pendiente de compilación. Confirmar el registro del nodo de renderizado y el inicio del firmware antes de evaluar los controladores gráficos de Android.
2. Verificar un dibujo Vulkan fuera de pantalla en la GPU y comparar todos los píxeles. Conservar el camino por software como referencia.
3. Capturar el estado del asistente al salir de navegación, comprobar la ventana enfocada y el lanzamiento de HOME. Corregir el contraste de navegación y correo. La causa de la pantalla negra permanece abierta.
4. Medir la cadencia desde el primer fotograma y la latencia de entrada. Investigar las lecturas fallidas del FT3518 y verificar la estabilidad durante sesiones largas.
5. Validar almacenamiento, microSD, recursos de MT6360 y control de alimentación con evidencia de la placa. La sesión actual usa datos temporales.
6. Completar servicios de fabricante y pruebas físicas de audio, telefonía, Wi-Fi, Bluetooth, cámaras, sensores, batería, carga y suspensión. Mantener separados los resultados en VM y en hardware.
7. Comprobar el arranque repetido, la recuperación ante fallos y la conservación del arranque original. Documentar la compatibilidad por versión de firmware.

## Después de completar el port

Crear un asistente que pida únicamente la ruta del ZIP del firmware Motorola compatible. El asistente verificará el ZIP, aplicará la receta de BloodRose y generará en la computadora del usuario un paquete listo para flashear en el OPPO Reno5 Lite CPH2205.

El firmware de Motorola y el paquete generado quedarán en la computadora del usuario. En GitHub se publicarán el asistente, los parches y la receta de generación.
