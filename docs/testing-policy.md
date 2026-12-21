# Política de pruebas

El [perfil #31g](phone-2026-12-21.md) ejecuta el asistente en RAM y mantiene la sesión abierta después de la carga. Los [diagnósticos de PowerVR](powervr-2026-12-21.md) terminan por separado. El perfil pasivo descrito más abajo es anterior a estas pruebas.

Las pruebas actuales están destinadas al OPPO Reno5 Lite CPH2205 concreto de desarrollo. Las herramientas públicas requieren identidad local explícita y mantienen comprobaciones de modelo, producto, versión, batería y antigüedad del preflight. No tienen una identidad real incluida ni deben actuar sobre otro teléfono.

El procedimiento usado para los ensayos documentados conserva el arranque normal de ColorOS y utiliza recovery para el kernel experimental. No se envían escrituras a boot, dtbo, vbmeta o super, ni se restaura automáticamente recovery al terminar. Esto describe las operaciones del procedimiento; no es una garantía general sobre todo comportamiento del firmware o ante una falla de hardware.

El PID1 de diagnóstico es de RAM. No se arranca init OEM, keymaster, vold ni el framework de Android en el perfil pasivo. No se montan datos de usuario. Se conserva el respaldo original en almacenamiento privado antes de experimentar.

Los fixtures host son sintéticos y se guardan separados de los paquetes ligados a un preflight real. Una imagen generada con identidad o preflight de prueba no debe usarse en un dispositivo.

## Interpretación de resultados

- Tres lecturas de un mismo reporte de arranque son tres capturas de una ejecución.
- Un getter de caché no es una lectura nueva del bus.
- VSEL expresa un ajuste nominal; PG y enable son estados de registros, no una medición eléctrica.
- Compilar, resolver símbolos o pasar tests simulados no valida hardware.
- El arranque de Linux y su consola no equivalen al arranque de Android.
- No se afirma protección CFI/SCS completa ni suspensión/reanudación sólo por comprobar opciones y comandos de compilación.

Los logs crudos permanecen privados porque pueden incluir seriales, comandos de arranque, autenticación de batería y otra información no destinada a publicación. El repositorio contiene resúmenes curados y hashes, no una copia de esos logs.
