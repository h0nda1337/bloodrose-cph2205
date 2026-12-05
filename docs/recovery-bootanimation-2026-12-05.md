# Animación de Motorola desde recovery

El primer objetivo gráfico es mostrar la animación de Android 14 del Moto G04 (`lion`) en la pantalla del OPPO Reno5 Lite CPH2205. Se verificó la ruta gráfica en dos ensayos ARM64 de QEMU. La primera prueba en el Oppo se detuvo antes de cargar Android.

## Resultados en QEMU

- La VM 33 usó ACK 6.6.89 #12, EGL por software con ANGLE y SwiftShader, y salida KMS por simpledrm. Tres fotogramas consecutivos de Motorola coincidieron con la paleta rojo anaranjada de BloodRose a 1080 × 2400. Se compararon los 2.592.000 píxeles RGB de cada fotograma, con cero diferencias.
- El candidato 09 repitió esos tres fotogramas con el kernel de recovery #14. Verificó y montó cinco volúmenes EROFS de solo lectura en RAM, pasó al `init` de Motorola con SELinux en `enforcing` y presentó por simpledrm. El supervisor apagó el guest por el plazo programado. QEMU cerró con código 0.
- En la VM 33 se registró el marcador del cambio de canales. En el candidato 09 el log muestreado omitió esa línea y el comprobante bruto conservó su fallo de diagnóstico. La comprobación independiente del framebuffer, el vínculo con el reproductor de Motorola y el apagado pasaron.

El filtro actúa en el búfer de scanout XRGB8888 que posee el compositor. Comprueba la identidad del sistema, la geometría, el borde negro y la huella RGB del fotograma antes de ajustar el color. El reproductor y el ZIP de Motorola se conservaron durante ambos ensayos.

[Comprobantes y huellas](../proof/verified-milestones-2026-12-05.json) · [Fuentes y parches de laboratorio](../diagnostics/bringup-2026-12-05/)

## Primera prueba física del kernel #14

Se verificó el modelo del Oppo en ColorOS F.72. Fastboot confirmó la escritura de `recovery` y aceptó la entrada directa. El Oppo se quedó en el logo de arranque y el puerto USB CDC del diagnóstico no apareció. La transferencia de los cinco volúmenes no comenzó. Tras un reinicio forzado, el usuario confirmó que ColorOS arrancó. La escritura del ensayo se limitó a `recovery`.

El iniciador exigía el sufijo literal `fps=6033` del panel Samsung antes de habilitar USB. Capturas físicas anteriores del mismo dispositivo muestran otros valores, entre ellos `6050`, `6032` y `6031`, con el mismo identificador de panel. La comprobación literal puede detener el arranque antes de USB. Falta el cmdline de este intento para confirmar la causa.

Los arranques físicos anteriores también mostraron `root=/dev/ram` en el cmdline. Queda por probar si en el kernel #14 eso selecciona ramfs y hace fallar la comprobación de capacidad de rootfs antes de USB.

## Interfaz de Android pendiente

Después de la animación, `system_server` falla en `DisplayDeviceConfig.loadBrightnessMapFromConfigXml` al usar el índice `-1` de una tabla de brillo vacía. En el framework base de Motorola, `config_screenBrightnessBacklight` y `config_screenBrightnessNits` tienen cero entradas en la configuración predeterminada. El servicio activa el fallback a esos recursos. Falta identificar la configuración u overlay que aporta el mapa en el firmware original y verificarlo en ejecución. El ensayo de animación todavía debe repetirse en el panel físico.
