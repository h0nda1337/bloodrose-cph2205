# Diagnóstico de HW Binder en QEMU

Este fragmento de init configura el dispositivo HW Binder privado de la VM e importa el gestor HIDL original del sistema Android. El ensayo local con kernel #12 registró `hwservicemanager` como gestor de contexto y recibió su propiedad de disponibilidad. La revisión publicada corrige la tokenización de los dos servicios de observación. Esa revisión pasó la prueba local del tokenizer de AOSP.

Empaqueta `hidl-manager-lab.rc` como `/bloodrose/hidl.rc` e impórtalo antes del perfil base. El perfil base debe montar BinderFS privado en `/binderlab`, preparar el espacio de nombres de APEX e importar la definición de logd del sistema. Ejecuta el ensayo únicamente en una VM con el sistema Android de origen montado en solo lectura.

Comprueba `BLOODROSE_HWBINDER_DAC_VERIFIED` y el código de salida del comprobador. La propiedad de disponibilidad por sí sola es insuficiente. Correlaciona el PID del binario original con una traza de retorno 0 de `binder_ioctl_set_ctx_mgr` y con el mensaje del daemon al entrar en su bucle de polling. Esta prueba cubre el gestor HIDL. Quedan por validar los HAL del Oppo y Keymaster.

Fragmento y documentación originales de BloodRose bajo BSD-2-Clause. [Código de referencia del gestor HIDL en AOSP Android 14](https://android.googlesource.com/platform/system/hwservicemanager/+/refs/tags/android-14.0.0_r2/service.cpp).
