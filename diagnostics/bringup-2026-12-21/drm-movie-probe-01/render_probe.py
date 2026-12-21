"""Add read-only sampled frame identity to an isolated copy of driver #20."""
import json
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRIVER = HERE.parent / 'kernel-build/kernel20-display-opaque-01/simpledrm.c'
DRIVER_PIN = 'f6790dc619120c169da2ea599d6e8fc56f173d3e414e27c1f770b91919e325df'
REFERENCE = HERE / 'reference-01.json'
REF_PIN = '379cb1bed4956fe64e5e38ab1ca24162cbcd20772374e4374a220668fbf9e878'


def once(code, fragment, replacement):
    if code.count(fragment) != 1:
        raise ValueError(f'Expected one occurrence of {fragment}')
    return code.replace(fragment, replacement)


def kernel():
    raw = DRIVER.read_bytes()
    ref = REFERENCE.read_bytes()
    if sha256(raw).hexdigest() != DRIVER_PIN or sha256(ref).hexdigest() != REF_PIN:
        raise ValueError('Unknown parent or frame table')
    signatures = ',\n\t\t'.join('0x' + r['signature'] + 'ULL' for r in json.loads(ref)['frames'])
    header = (HERE / 'movie_record.h').read_text() + '\n'
    header += once((HERE / 'movie_sample.h').read_text(), '/* BLOODROSE_LOCAL_SIGNATURES */', signatures)
    code = once(raw.decode(), 'struct br_phase_update {',
                header + '\nstruct br_phase_update {\n\t__u8 movie_tag;')
    code = once(code, '\tbr_phases.magic = BR_PHASE_MAGIC;', '''	br_movie.magic = BR_MOVIE_MAGIC;
	br_movie.count = index + 1;
	br_movie.last_completion = completion;
	br_movie.tags[index] = 0;
	br_phases.magic = BR_PHASE_MAGIC;''')
    code = once(code, '\t\tbr_phases.clips[index] = update->clips;', '''		br_phases.clips[index] = update->clips;
		if (update->clips == 1)
			br_movie.tags[index] = update->movie_tag;''')
    code = once(code, '\tif (offset == BR_PHASE_OFFSET) {', '''	if (offset == BR_MOVIE_OFFSET) {
		if (size < sizeof(br_movie))
			return -EINVAL;
		spin_lock_irqsave(&br_cadence_lock, flags);
		memcpy(dst, &br_movie, sizeof(br_movie));
		spin_unlock_irqrestore(&br_cadence_lock, flags);
		return sizeof(br_movie);
	}
	if (offset == BR_PHASE_OFFSET) {''')
    code = once(code, '\tmemset(&br_phases, 0, sizeof(br_phases));',
                '\tmemset(&br_movie, 0, sizeof(br_movie));\n\tmemset(&br_phases, 0, sizeof(br_phases));')
    # The sample is outside the opaque copy timer. It is part of total frame latency.
    code = once(code, '''			if (timing)
				br_phase_clip(&phase, start_ns, ktime_get_ns(), 0);''', '''			if (timing) {
				br_phase_clip(&phase, start_ns, ktime_get_ns(), 0);
				if (!phase.invalid && phase.clips == 1)
					phase.movie_tag = br_movie_sample(shadow_plane_state->data[0].vaddr);
			}''')
    return code
