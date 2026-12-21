# Evidencia pública de BloodRose

[21 de diciembre de 2026](verified-milestones-2026-12-21.json) · [5 de diciembre](verified-milestones-2026-12-05.json) · [4 de diciembre](verified-milestones-2026-12-04.json) · [2 de diciembre](verified-milestones.json)

Cada archivo representa una fecha. El inicial conserva las limitaciones del kernel #8. El más reciente separa los perfiles de Android, la cronología de pantalla, los diagnósticos de PowerVR y el inventario de compilaciones. La fecha de la entrega es el 21 de diciembre de 2026.

Los hashes de los informes identifican las muestras locales utilizadas para elaborar los resúmenes. Los registros completos permanecen privados. Los contadores de entrada no incluyen coordenadas. La verificación de arranque normal es independiente de que un ensayo haya cumplido su objetivo.

Desde la raíz del repositorio, `python3 -B tools/verify_publication.py` coteja los archivos públicos con el manifiesto. Se comprueban los bytes exactos, incluidos los finales de línea. La prueba de integridad no accede al dispositivo ni comprueba sus prestaciones.
