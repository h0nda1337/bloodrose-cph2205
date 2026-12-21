/* Host checks appended to the existing guarded copy dispatch test. */
    assert(br_movie.magic == BR_MOVIE_MAGIC && br_movie.count == 8);
    assert(br_movie.last_completion == br_phases.last_completion);
    for (unsigned j = 0; j < 128; ++j) assert(br_movie.tags[j] == 0);
    for (unsigned tag = 1; tag <= 102; ++tag) {
        u32 *rgb = (u32 *)source;
        for (unsigned y = 75; y < HEIGHT; y += 150)
            for (unsigned x = 45; x < WIDTH; x += 90) {
                u32 color;
                assert(fread(&color, sizeof(color), 1, stdin) == 1);
                rgb[y*WIDTH+x] = color | ((tag * 87u) << 24);
            }
        assert(br_movie_sample(rgb) == tag);
        rgb[75*WIDTH + 45] ^= 1;
        assert(br_movie_sample(rgb) == 0);
        rgb[75*WIDTH + 45] ^= 1;
    }
    assert(getchar() == EOF);
    reference(expected, WC, source, PITCH, full);
    dispatch(&device, &fb, &shadow, &all, 1, true);
    assert(br_movie.tags[8] == 102);
    compare();
    memset(source, 0, PITCH*HEIGHT);
    reference(expected, WC, source, PITCH, full);
    dispatch(&device, &fb, &shadow, &all, 1, true);
    assert(br_movie.tags[9] == 103 && br_phases.low[9] == 100);
    compare();
    /* Partial damage, mixed updates and repeated full clips are unknown. */
    struct drm_rect twice[] = {full, full};
    dispatch(&device, &fb, &shadow, parts, 3, true);
    dispatch(&device, &fb, &shadow, mixed1, 2, true);
    dispatch(&device, &fb, &shadow, mixed2, 2, true);
    dispatch(&device, &fb, &shadow, twice, 2, true);
    for (unsigned j = 10; j < 14; ++j) assert(br_movie.tags[j] == 0);
    compare();
    assert(br_movie.count == 14 && br_movie.last_completion == br_phases.last_completion);
    struct br_phase_update mark = { .clips = 1, .movie_tag = 103, .total_ns = 1 };
    for (unsigned j = 14; j < 132; ++j) {
        mark.first_ns = ktime_get_ns();
        mark.last_ns = mark.first_ns + 1;
        br_cadence_copied(&device, &mark);
    }
    assert(br_movie.count == 128 && br_movie.last_completion == br_cadence_ns[127]);
    assert(br_movie.tags[127] == 103 && br_movie.last_completion == br_phases.last_completion);
    /* The original test prints counters for its original portion. */
    fallbacks = saved_fallbacks;
