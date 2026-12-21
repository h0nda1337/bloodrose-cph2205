"""Render a cadence-only change against the original #17 display translation unit."""
import argparse
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE_SHA = "95b1d3e2aeca62c8f10ee9d0313ae36f969f273d3ab7c808824ab2f05ea85e1d"


def render(base):
    if sha256(base).hexdigest() != BASE_SHA:
        raise ValueError("Expected the physically tested #17 display source")
    text = base.decode()
    hook = (HERE / "driver.h").read_text()
    edits = [
        ("struct simpledrm_device {", "struct simpledrm_device {\n\tbool br_cadence_enabled;"),
        ("static void simpledrm_primary_plane_helper_atomic_update(", hook + "\nstatic void simpledrm_primary_plane_helper_atomic_update("),
        ("struct drm_rect damage;\n\tint ret, idx;", "struct drm_rect damage;\n\tint ret, idx;\n\tbool copied = false;"),
        ("    fb, &damage);\n\t}\n\n\tdrm_dev_exit(idx);",
         "    fb, &damage);\n\t\tcopied = true;\n\t}\n\tif (copied)\n\t\tbr_cadence_copied(sdev);\n\n\tdrm_dev_exit(idx);"),
        ("\t\tbr_control_execute(sdev);",
         "\t\tbr_control_execute(sdev);\n\t\tif (str_has_prefix(sdev->br_status, \"outcome=applied-stable \") ||\n"
         "\t\t    str_has_prefix(sdev->br_status, \"outcome=already-retired \"))\n"
         "\t\t\tWRITE_ONCE(sdev->br_cadence_enabled, true);"),
        ('\t\tdev_warn(&pdev->dev, "CPH2205 recovery display control unavailable\\n");',
         '\t\tdev_warn(&pdev->dev, "CPH2205 recovery display control unavailable\\n");\n'
         '\telse\n\t\tbr_cadence_register(pdev, sdev);'),
    ]
    for a, b in edits:
        if text.count(a) != 1:
            raise ValueError(f"Unexpected display source at {a!r}")
        text = text.replace(a, b)
    return text


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    rendered = render(args.source.read_bytes()).encode()
    with args.output.open("xb") as out:
        out.write(rendered)
    print(sha256(rendered).hexdigest())
