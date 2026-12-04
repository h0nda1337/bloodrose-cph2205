# Gráficos y pantalla táctil del CPH2205

## Pantalla y PowerVR

El recovery de BloodRose mostró patrones en el panel físico con simpledrm/KMS. También pasó un intercambio DMA-BUF de 16 KiB entre dos procesos. La interfaz de Android y la aceleración EGL en el Oppo siguen pendientes.

El reloj `mfg_bg3d` del MT6779 coincide entre ColorOS F.72 y el proveedor de ACK 6.6 en su identificador, reloj padre, bit y registros de control. El dispositivo declara `mediatek,mt6779-mfgcfg` y BloodRose #12 tiene deshabilitado el proveedor. El [fragmento experimental](../kernel/mt6779-mfgcfg.fragment) lo selecciona como módulo y queda pendiente de compilar y probar. PowerVR todavía requiere integrar los relojes de dominio del MT6779, DVFS y la interfaz que usa el controlador de gráficos de ColorOS.

## I²C0 y FT3518

El kernel #11 de recovery enlazó el controlador nativo de MediaTek y enumeró `i2c-0` en el Oppo, con los dos clientes táctiles deshabilitados. Se comprobó después el regreso a ColorOS. El enlace del cliente FocalTech a `0x38` se había observado en ColorOS. La captura del gesto quedó vacía.

El análisis de F.72 confirmó la identificación normal del FT3518 (`0x54` y `0x52` en los registros `0xA3` y `0x9F`) y la lectura de reportes en dos ventanas (`0x01` y `0x10`). El GPIO de 2,8 V usa nivel físico alto para encender y bajo para apagar. Habilitar el cliente en recovery y comprobar el estado de los pines, la secuencia de alimentación, las interrupciones y los eventos táctiles siguen pendientes.
