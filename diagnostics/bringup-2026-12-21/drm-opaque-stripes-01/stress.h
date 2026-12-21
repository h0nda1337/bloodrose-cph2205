/* Included inside the #20 alpha/padding/reference harness. */
    unsigned start_index = br_cadence_count;
    unsigned scalar_frames = 0, completed = 0;
    for (unsigned n = 0; n < 80; ++n) {
        unsigned sample = br_cadence_count;
        assert(sample < BR_CADENCE_CAP);
        caller.flags = irq = hotplug = fail_task = fail_preempt = fail_queue = 0;
        online = cpu_active_mask = hk = caller.cpus_ptr = 255;
        local_cpu = 0;
        device.br_stripes = &queue_mock;
        delay_mask = (n & 3) << 1;
        spawn_early = !(n % 5);
        unsigned want = 0;
        switch (n % 20) {
            case 0: online=1; break;
            case 1: online=3; break;
            case 2: cpu_active_mask=3; break;
            case 3: hk=3; break;
            case 4: caller.cpus_ptr=5; break;
            case 5: caller.flags=PF_KTHREAD; break;
            case 6: caller.flags=PF_MEMALLOC; break;
            case 7: irq=1; break;
            case 8: hotplug=1; break;
            case 9: fail_task=1; break;
            case 10: fail_preempt=1; break;
            case 11: device.br_stripes=NULL; break;
            case 12: fail_queue=1; break;
            case 13: fail_queue=2; break;
            case 14: local_cpu=7; online=0x89; want=1; break;
            case 15: local_cpu=3; caller.cpus_ptr=0x2a; want=1; break;
            default: want=1; break;
        }
        for (unsigned band = 0; band < 3; ++band) {
            source[band * 800 * PITCH] ^= (unsigned char)(n+1);
            source[(band+1) * 800 * PITCH-2] ^= (unsigned char)(n+2);
        }
        reference(expected, WC, source, PITCH, full);
        unsigned before = atomic_load(&barriers);
        dispatch(&device, &fb, &shadow, &all, 1, true);
        compare();
        assert(br_phases.count == sample+1 && br_cadence_ns[sample]);
        assert(br_phases.clips[sample] == want && br_phases.low[sample] == want*100);
        assert(!br_phases.high[sample] && !pending && !pinned && !held && !writes);
        assert(atomic_load(&barriers) == before + (want ? 3u : fail_queue == 2 ? 2u : 1u));
        assert(submitted == retired && submitted == joined);
        if (want) ++completed; else ++scalar_frames;
    }
    assert(br_cadence_count == start_index+80 && completed==24 && scalar_frames==56);
    br_release_stripes(&queue_mock);
    device.br_stripes = NULL;
    possible = 2;
    br_prepare_stripes(&pdev, &device); assert(!device.br_stripes);
    possible = 8; alloc_fail=1;
    br_prepare_stripes(&pdev, &device); assert(!device.br_stripes);
    alloc_fail=0; devm_fail=1;
    br_prepare_stripes(&pdev, &device); assert(!device.br_stripes && reclaimed==2);
    printf("{\"stress_frames\":80,\"three_stripes\":%u,\"scalar_fallback\":%u,"
           "\"workers\":%lu,\"initialized_and_drained\":%lu,\"setup_rejections\":3}\n",
           completed, scalar_frames, launches, retired);
