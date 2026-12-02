/*
 * Copyright (C) 2008 The Android Open Source Project
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 * http://www.apache.org/licenses/LICENSE-2.0
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 */
/* Minimal LP64 ABI projection of pinned AOSP14r2 hardware/hardware.h.
 * No graphics types, methods or hardware APIs beyond common HMI layout.
 * Original complete header and its provenance are preserved separately.
 */
#ifndef BLOODROSE_HMI_ABI_H
#define BLOODROSE_HMI_ABI_H
#include <stddef.h>
#include <stdint.h>
struct hw_module_t;
struct hw_device_t;
typedef struct hw_module_methods_t {
    int (*open)(const struct hw_module_t *, const char *, struct hw_device_t **);
} hw_module_methods_t;
typedef struct hw_module_t {
    uint32_t tag;
    uint16_t module_api_version;
    uint16_t hal_api_version;
    const char *id;
    const char *name;
    const char *author;
    hw_module_methods_t *methods;
    void *dso;
    uint64_t reserved[32-7];
} hw_module_t;
#define HARDWARE_MODULE_TAG ((uint32_t)0x48574d54)
_Static_assert(sizeof(void *) == 8, "LP64 only");
_Static_assert(sizeof(hw_module_t) == 248, "AOSP LP64 common module size");
_Static_assert(offsetof(hw_module_t,id) == 8, "HMI id offset");
_Static_assert(offsetof(hw_module_t,methods) == 32, "HMI methods offset");
_Static_assert(offsetof(hw_module_t,dso) == 40, "HMI dso offset");
_Static_assert(sizeof(hw_module_methods_t) == 8, "single open pointer, never called");
#endif
