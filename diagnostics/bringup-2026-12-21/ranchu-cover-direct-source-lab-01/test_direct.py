"""A/B on the local host. Compare both complete CPU copy paths and every output byte."""
import argparse
import ctypes as C
from hashlib import sha256
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROFILE = ROOT / "ranchu-bootanimation-cover-profile-01"
REVIEW = PROFILE / "artifacts-01/review-source"
COMMON = ROOT / "ranchu-bootanimation-scanout-palette-17088453-01/artifacts-01/review-source"
COPY = ROOT / "ranchu-composer-build-17088453-01/artifacts-01/review-source/system/hwc3"
sys.path.insert(0, str(ROOT / "simpledrm-vm-panel-01"))
from verify_panel_cover import PngReader, movie_archive, ZIP_SHA256, panel_frame


def replace(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f"Expected one source anchor {before!r}")
    return text.replace(before, after)


def library(directory):
    # Keep the proven filter's SHA, palette, interpolation and format checks.
    # Only its source channel order, row addresses and output ownership differ.
    verification = json.loads((PROFILE/"artifacts-01/build.json").read_bytes())
    for name, digest in verification["source_sha256"].items():
        if sha256((REVIEW/name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Changed source {name}")
    cover = (REVIEW/"BootMovieCover.h").read_text().split("inline void CoverKnownMotorolaMovie(",1)[1]
    cover = "inline void DirectCover(const uint8_t* input, uint32_t inputPitch, " + cover
    cover = replace(cover, "destination + uint64_t(top + y) * pitch", "input + uint64_t(top + y) * inputPitch")
    cover = replace(cover, "a[2 - c]", "a[c]")
    cover = replace(cover, "b[2 - c]", "b[c]")
    cover = replace(cover, "      }\n    }\n  };\n\n  // Enlarge", "      }\n      out[x * 4 + 3] = 255;\n    }\n  };\n\n  // Enlarge")
    cover = cover[:cover.index("  // Enlarge")]+"  for (int y = 0; y < height; ++y) writeRow(y);\n}\n"
    palette = (REVIEW/"BootScanoutPalette.h").read_text().split("inline ContentTint TintKnownXrgbMovie(",1)[1]
    palette = "inline ContentTint DirectTint(" + palette[:palette.index("  // No writes before")]
    palette = replace(palette, "uint8_t* ownedDestination", "const uint8_t* source")
    palette = replace(palette, "std::string_view fingerprint)", "std::string_view fingerprint, uint8_t* out, uint32_t outPitch)")
    palette = palette.replace("ownedDestination","source")
    palette = replace(palette, "packedRgb[x * 3] = row[x * 4 + 2]", "packedRgb[x * 3] = row[x * 4]")
    palette = replace(palette, "packedRgb[x * 3 + 2] = row[x * 4]", "packedRgb[x * 3 + 2] = row[x * 4 + 2]")
    header = "namespace bloodrose::palette {\n"+cover+palette+"  DirectCover(source,pitch,out,outPitch);\n  return ContentTint::Covered;\n}\n}\n"
    (directory/"direct.generated.h").write_text(header)
    result = directory/"lab.so"
    subprocess.run(["clang++-19","-std=c++17","-Werror","-Wall","-Wextra","-O2","-fPIC","-shared",
                    "-I",str(directory),"-I",str(REVIEW),"-I",str(COMMON),"-I",str(COPY),
                    str(HERE/"direct.cpp"),"-o",str(result)],check=True)
    lab=C.CDLL(str(result)).run
    lab.argtypes=[C.c_int,C.c_void_p,C.c_uint64,C.c_uint,C.c_uint,C.c_void_p,C.c_uint64,
                  C.c_uint,C.c_uint,C.c_uint,C.c_int,C.POINTER(C.c_double)]
    lab.restype=C.c_int
    return lab


def source_panel(rgba, width, height, stride, offset):
    source=bytearray([0xad])*(offset+stride*height+17)
    portrait=panel_frame(rgba,(width,height))
    for y in range(height):
        start=offset+y*stride
        end=start+width*4
        for c in range(3):
            source[start+c:end:4]=portrait[y*width*3+c:(y+1)*width*3:3]
        source[start+3:end:4]=bytes([(y*3)&255,(y*5)&255])*(width//2)
    return source


def main(args):
    os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
    references={row["frame"]:row["reference_rgb_sha256"] for row in json.loads((PROFILE/"comparison.json").read_bytes())["per_frame"]}
    reader=PngReader()
    measurements=[]
    controls=[]
    with TemporaryDirectory(prefix="br-direct-") as tmp, movie_archive() as zip_file:
        lab=library(Path(tmp))
        for index,(name,oracle) in enumerate(references.items()):
            rgba=reader.read(zip_file.read(name))
            width,height=1080,2400
            src_pitch=(4320,4335,4352)[index%3]
            dst_pitch=(4371,4352,4320)[index%3]
            offset=(0,9,17)[index%3]
            source=source_panel(rgba,width,height,src_pitch,offset)
            src_digest=sha256(source).digest()
            template=bytearray([0xbb])*(7+height*dst_pitch+19)
            buffers=[template[:],template[:]]
            initial=[(C.c_ubyte*len(buf)).from_buffer(buf) for buf in buffers]
            source_array=(C.c_ubyte*len(source)).from_buffer(source)
            durations=[[],[]]
            def dispatch(mode,minor=0,other=0):
                elapsed=C.c_double()
                result=lab(mode,source_array,(height-1)*src_pitch+offset+width*4-minor,
                           src_pitch,offset,C.byref(initial[mode],7),(height-1)*dst_pitch+width*4,
                           dst_pitch,width,height,other,C.byref(elapsed))
                return result,elapsed.value
            for rep in range(args.repeats):
                for mode in ((0,1) if (index+rep)%2==0 else (1,0)):
                    buffers[mode][:]=template
                    rc,ms=dispatch(mode)
                    if rc!=5: raise ValueError((name,mode,rc))
                    durations[mode].append(ms)
                if buffers[0]!=buffers[1]: raise ValueError(f"Byte mismatch {name}")
            rgb=bytearray(width*height*3)
            for y in range(height):
                dst=7+y*dst_pitch
                end=dst+width*4
                for c in range(3):
                    rgb[y*width*3+c:(y+1)*width*3:3]=buffers[1][dst+2-c:end:4]
                if (buffers[1][dst+3:end:4]!=b"\xff"*width or
                    buffers[1][end:dst+dst_pitch]!=template[end:dst+dst_pitch]):
                    raise ValueError("Padding or X changed")
            if sha256(rgb).hexdigest()!=oracle or buffers[1][:7]!=template[:7] or buffers[1][-19:]!=template[-19:]:
                raise ValueError(f"Reference mismatch {name}")
            if sha256(source).digest()!=src_digest: raise ValueError("Input modified")
            measurements.append({"frame":name,"baseline_ms":durations[0],"direct_ms":durations[1]})
            if index==0:
                for control,position,minor,other,expected in [
                        ("overlaid last pixel",offset+(height-1)*src_pitch+(width-1)*4,0,0,2),
                        ("unknown central pixel",offset+1200*src_pitch+500*4+1,0,0,3),
                        ("wrong build",None,0,1,0),("source truncated",None,1,0,-1)]:
                    if position is not None: source[position]^=1
                    for mode in (0,1):
                        buffers[mode][:]=template
                        if dispatch(mode,minor,other)[0]!=expected: raise ValueError(control)
                    if buffers[0]!=buffers[1]: raise ValueError(control)
                    if position is not None: source[position]^=1
                    controls.append(control)
    summary={}
    for key in ("baseline_ms","direct_ms"):
        ordered=sorted(statistics.median(m[key]) for m in measurements)
        summary[key]={"median":round(statistics.median(ordered),3),"p95":round(ordered[(95*len(ordered)+99)//100-1],3)}
    receipt={"scope":"Single host CPU, CPU pixel path only; no device/DRM/VM", "zip_sha256":ZIP_SHA256,
             "frames":len(measurements),"repeats":args.repeats,"controls":controls,"all_pixels_oracle":True,
             "all_x_padding_source_bytes_checked":True,"benchmark":summary,"measurements":measurements}
    with args.output.open("x") as file:
        json.dump(receipt,file,indent=2)
        file.write("\n")
    print(json.dumps(summary))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--repeats",default=3,type=int,choices=range(1,10))
    main(p.parse_args())
