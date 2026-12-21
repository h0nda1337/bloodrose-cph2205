"""Use the sealed diskless #14 runner with an observer that follows all updates."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
RAM = HERE.parent / "recovery-volume-bundle-01/handoff/ram14"
sys.path.insert(0, str(RAM))
import run_candidate as runtime
from verify_panel_cover import cover_references


def observe(process, qmp, console_path, output, scratch, geometry, expected_frames, palette=False,
            framework_probe=False, panel_cover=False):
    if not framework_probe and not panel_cover:
        raise ValueError("Use the approved bounded framework or full-panel profile")
    movie_names = cover_references() if panel_cover else {}
    start = time.monotonic()
    seen, saved = set(), []
    saved_counts = {True: 0, False: 0}
    updates = 0
    capture_at = start
    trace = ""
    raw = scratch / "buffer-scanout.raw"
    width, height, stride = geometry
    with console_path.open(errors="replace") as console, (output / "scanout-timeline.jsonl").open("x") as timeline:
        while process.poll() is None and time.monotonic() < start + 825:
            trace += console.read()
            now = time.monotonic()
            current = trace.count("br_simpledrm_update: ")
            if runtime.locates_bootanimation(trace) and (current != updates or now >= capture_at):
                raw.unlink(missing_ok=True)
                try:
                    qmp.execute("pmemsave", val=runtime.FRONTBUFFER, size=height * stride, filename=str(raw))
                except (EOFError, OSError):
                    if "BR_RAM14 stage=runtime-observation-deadline" in trace:
                        break
                    raise
                frame = runtime.scanout_ppm(raw.read_bytes(), width, height, stride)
                pixel_hash = sha256(memoryview(frame)[frame.index(b"\n255\n") + 5:]).hexdigest()
                exact = pixel_hash in expected_frames
                output_name = None
                if pixel_hash not in seen and saved_counts[exact] < (16 if exact else 3):
                    path = output / f"bootanimation-{len(saved):02}.ppm"
                    path.write_bytes(frame)
                    saved.append(path)
                    saved_counts[exact] += 1
                    output_name = path.name
                seen.add(pixel_hash)
                timeline.write(json.dumps({"host_s": round(now - start, 3), "scanout_updates": current,
                                           "rgb_sha256": pixel_hash, "matches_original_movie": exact,
                                           "original_members": [name for name, _ in movie_names.get(pixel_hash, ())],
                                           "capture": output_name}) + "\n")
                timeline.flush()
                updates = current
                capture_at = now + 8
            time.sleep(0.25)
    return saved


if __name__ == "__main__":
    directory = Path(sys.argv[1]).resolve()
    if directory.parent != RAM or not json.loads((directory / "prepared.json").read_text()).get("buffer_return_observer"):
        raise SystemExit("A prepared buffer-observer candidate under RAM14 is required")
    runtime.observe = observe
    runtime.run(directory)
