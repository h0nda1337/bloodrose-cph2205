"""Transform only the verified #20 recovery copy. Offline, no build or install actions."""
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "kernel-build/kernel20-display-opaque-01"
SOURCE_SHA = "f6790dc619120c169da2ea599d6e8fc56f173d3e414e27c1f770b91919e325df"
START = "static noinline bool br_opaque_frame("
END = "static void simpledrm_primary_plane_helper_atomic_update("


def change(code, before, after):
    if code.count(before) != 1:
        raise ValueError("Unexpected #20 source hook: " + before[:35])
    return code.replace(before, after)


def kernel():
    data = (BASE / "simpledrm.c").read_bytes()
    if sha256(data).hexdigest() != SOURCE_SHA:
        raise ValueError("Changed #20 driver")
    code = data.decode()
    scalar = code[code.index(START):code.index(END)]
    loop = scalar[scalar.index("\tfor (y = 0; y < 2400; y++) {"):scalar.index("\n\treturn true;")]
    stripes = change((HERE / "stripes.h").read_text(), "\t/* BR_INSERT_LOOP */",
                     change(loop, "y < 2400", "y < 800"))
    enhanced = change(scalar, "const struct drm_rect *clip)", "const struct drm_rect *clip,\n"
                      "\t\t\t\t    bool *striped)")
    enhanced = change(enhanced, "\tif (!READ_ONCE", "\t*striped = false;\n\tif (!READ_ONCE")
    enhanced = change(enhanced, loop, """	if (br_parallel_copy(sdev, line, out)) {
		*striped = true;
		return true;
	}
""" + loop + "\n\twmb();")
    code = change(code, scalar, stripes + "\n" + enhanced)
    code = change(code, "struct simpledrm_device {", "struct simpledrm_device {\n"
                  "\tstruct workqueue_struct *br_stripes;")
    code = change(code, "\t\tu64 start_ns = 0;", "\t\tu64 start_ns = 0;\n\t\tbool striped;")
    code = change(code, "&dst, &damage, &dst_clip)) {\n\t\t\tif (timing)",
                  "&dst, &damage, &dst_clip,\n\t\t\t\t    &striped)) {\n"
                  "\t\t\tif (!striped)\n\t\t\t\tphase.invalid = true;\n\t\t\telse if (timing)")
    code = change(code, "not entirely served by the opaque path", "not entirely served by three stripes")
    code = change(code, "\telse\n\t\tbr_cadence_register(pdev, sdev);",
                  "\telse {\n\t\tbr_cadence_register(pdev, sdev);\n"
                  "\t\tbr_prepare_stripes(pdev, sdev);\n\t}")
    return code
