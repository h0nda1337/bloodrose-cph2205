"""Use the opaque full-frame path only after #19's original opt-in handoff."""
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "kernel-build/kernel19-display-phase-01"
BASE_SHA = "300c7d40f025edbeee040750e683358a865450b31dc91ffefc0244af5db44bf2"
HOOK = "static void simpledrm_primary_plane_helper_atomic_update("
PREVIOUS = """		ret = drm_fb_blit(&dst, &sdev->pitch, sdev->format->format, shadow_plane_state->data,
			    fb, &damage);
		if (timing)
			br_phase_clip(&phase, start_ns, ktime_get_ns(), ret);"""
COPY = """		if (br_opaque_frame(sdev, fb, shadow_plane_state->data, &dst, &damage, &dst_clip)) {
			if (timing)
				br_phase_clip(&phase, start_ns, ktime_get_ns(), 0);
		} else {
			/* Preserve BRCAD for generic work. A zero BRBLIT pair marks
			 * any update not entirely served by the opaque path.
			 */
			phase.invalid = true;
			drm_fb_blit(&dst, &sdev->pitch, sdev->format->format,
				    shadow_plane_state->data, fb, &damage);
		}"""


def kernel():
    source = (BASE / "simpledrm.c").read_bytes()
    if sha256(source).hexdigest() != BASE_SHA:
        raise ValueError("Changed kernel #19 source")
    code = source.decode()
    if code.count(HOOK) != 1 or code.count(PREVIOUS) != 1:
        raise ValueError("Unexpected display update hooks")
    return code.replace(HOOK, (HERE / "opaque.h").read_text() + "\n" + HOOK).replace(PREVIOUS, COPY)
