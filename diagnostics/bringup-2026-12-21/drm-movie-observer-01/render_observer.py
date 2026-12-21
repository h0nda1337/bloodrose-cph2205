"""Render an isolated observer from the pinned #20 source. Does not build a launcher."""
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "drm-opaque-copy-01/launcher-01/source/handoff/ram14/observer.h"
ABI = HERE.parent / "drm-movie-probe-01/movie_record.h"
PIN = "26739f9a42d54e3b68ff46f9e94faa2297e88eb2dec462e94cc29a40558320b2"


def render():
    raw = BASE.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("Unrecognized observer source")
    text = raw.decode()
    extra = (HERE / "movie_usb.h").read_text().replace('#include "movie_record.h"', ABI.read_text())
    start = "static void br_phase_send(void)"
    end = "    (void)brcad_send(line);\n}"
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError("Observer anchors changed")
    return text.replace(end, "    if (!brcad_send(line)) br_movie_send(&report);\n}").replace(
        start, extra + "\n" + start).encode()


if __name__ == "__main__":
    data = render()
    with (HERE / "observer.h").open("xb") as stream:
        stream.write(data)
    print(sha256(data).hexdigest())
