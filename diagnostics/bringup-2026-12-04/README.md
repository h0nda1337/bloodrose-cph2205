# Fuentes del laboratorio del 4 de diciembre

- `vm/` conserva el bootstrap, el lanzador QEMU y los perfiles de init para APEX, ART, fs-verity, zygote, almacenamiento y HIDL. Los perfiles reciben imágenes de origen verificadas, una política SELinux compilada y un initramfs construidos localmente. Las composiciones de la VM usan discos de solo lectura y datos de prueba en RAM. Los archivos privados se proporcionan por separado en las rutas relativas que indica el lanzador.
- `i2c0/` contiene el colector sysfs y su fixture. El ensayo físico identificó el controlador y el adaptador mientras las dos entradas táctiles seguían deshabilitadas. El fixture cubre numeración dinámica, clientes inesperados y discrepancias de driver o DT.
- `cph2205-ft3518-frame-01/` y `cph2205-ft3518-input-01/` contienen el decodificador, el adaptador Type-B y sus fixtures. Las tramas usadas por estos fixtures son sintéticas. La captura de tramas físicas sigue pendiente.
- `console12-watchdog-02/` contiene la revisión del guardián que se probó con SELinux enforcing en una VM. La integración del transporte USB y la verificación de retorno en el teléfono quedan pendientes.

El perfil HIDL histórico usa el RC que se ejecutó en esa prueba. La versión preparada para repetir la comprobación del cliente se encuentra en [`../hidl-manager/`](../hidl-manager/). El código reproducible de stock se obtiene de las fuentes y del firmware respectivos. Consulta [los resultados](../../proof/verified-milestones-2026-12-04.json) para ver el alcance de cada ensayo.
