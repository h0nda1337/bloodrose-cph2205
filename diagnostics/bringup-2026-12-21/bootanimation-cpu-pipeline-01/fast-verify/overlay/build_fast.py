"""Private EROFS for a future diskless VM. Keep #31 validation and also compare byte metadata to #33."""
from argparse import ArgumentParser
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
FAST, APP, ROOT = HERE.parents[:3]
TRIAL = FAST / "trial-01"
OLD = APP / "overlay/image-01"
VM = ROOT / "recovery-volume-bundle-01/handoff/ram14/candidate-33-cpu-player"
PLAYER = "349162c4b8d467c0ef7880a88bc3ec8dc24f54c5e0179352d9673076acd94735"
BUILD = "0c41d3109d6408c0ca40b04acd372ac3bd99dc7c78859864665b2e752d787944"
PROOF33 = "6f714353cbe24403a1c93738fc200778298580af502242a70846b43b616a4d0d"
SEAL33 = "4e004ac7bad87121d17adf0cbb045e3fd984f90c2671e809558dbf37e8b577f1"
RUN33 = "1555f2ab9d14fd09466f0f2d6252988ed76cb4b79bc377f8378aa233019a056e"
CRYPTO = "52df2e2f8f6025cb4d9d102d5cde04ced7cba8167601f54b4afc2f4d49ebc56d"
APEX = "4abd6a21c77aacaa5c1b29406328af6a08717ab05d68ac2665357670d4653d1b"
PAYLOAD = "a739e98a3f40879f48a26c31ad39ea40b02aaca26548d70b170aa3ab4aa17d9e"
BIONIC = {
    "libc.so":"44f78e917c5b100416be2132a82e493fb7fda92e49507635b6c5f1e9b0b073af",
    "libdl.so":"26bc3f69c2e51373c44bfee4c22451d2e12dab3cae5e61af361e2eb72141e763",
    "libm.so":"ff780dcc9008e05eefb5a2b11cf2277c25a5a30b55070a3984626dbb75d96de9",
    "linker64":"f4edb68ed23cdd1cf9bf3ffc7797570d84b5987edfd9c0d8b3202cd844841bb7",
}
BUILDER = "4d29fa399cc88adffb5ed8b7b4ce59460ad1bea0d5d18fd1c0293b1eb7fa1744"
TOOLS = {
    "software-hwc-cuttlefish-01/build_vendor_overlay.py":"8d41b2355b71f609c522092707c97c7f31a38abe69f9ed9907593473f5f67fca",
    "kernel14-physical-launcher-01/transport.py":"1e43ad6f0fc443311d4729d2e11ffc9435ea50b74cce39d9b8e5229fffbf05a7",
    "recovery-volume-bundle-01/transport.py":"7dcfaf054a9a5754bac2012dbdafa1d48e07d94458c163708d5a655721dd37a8",
    "recovery-volume-bundle-01/volumes.py":"119d502ed33b49655ba43b9f42e3ed4095b30d90470166f7c2bde35220081f8d",
    "tools/inventory_erofs.py":"0d681a1857cb30ef69e8fc0169a04d1d3485939261deb06e1df289c3b6d61665",
    "tools/rebuild_erofs_vndk31_tar.py":"9e380123f6a5e79971461bb53ae6f8d41a1acd776fd63acf50db7d06c10e7c4d",
}


def need(ok, why):
    if not ok:
        raise ValueError(why)


def control_builder():
    source = APP/"overlay/build_overlay.py"
    for path,pin in [(source, BUILDER), *((ROOT/file, digest) for file,digest in TOOLS.items())]:
        need(path.resolve() == path and sha256(path.read_bytes()).hexdigest() == pin, "Changed tool "+str(path))
    spec = spec_from_file_location("verified_control_builder", source)
    br = module_from_spec(spec)
    spec.loader.exec_module(br)
    need(br.ROOT == ROOT and br.HERE == OLD.parent, "Unexpected builder location")
    return br


def control33(br):
    def doc(path,pin):
        return json.loads(br.checked(path,pin).read_bytes())
    proof = doc(OLD/"verification.json", PROOF33)
    seal = doc(VM/"cpu-guest-check.json", SEAL33)
    run = doc(VM/"run.json", RUN33)
    br.checked(VM/"guest-console.log", run["console_sha256"])
    prepared = doc(VM/"prepared.json", seal["prepared_sha256"])
    volumes = br.load_manifest(OLD/"manifest.json",proof["manifest_sha256"])
    br.checked(OLD/br.IMAGE,proof["image_sha256"])
    original = doc(APP/"native-01/build.json",proof["player_build_sha256"])
    br.checked(APP/"native-01/bootanimation", original["sha256"])
    need(run["passed"] and run["qemu_exit_code"] == 0 and not run["internal_errors"] and
         run["attached_block_drives"] == 0 and run["block_inventory_checked_before_cpu_start"] is True
         and proof["verified"] and proof["vm_only"] and proof["fsck_verified"] and proof["comparison"]["verified"]
         and proof["comparison_to_control"]["added"] == ["bootanimation"] and seal["receipt_sha256"] == PROOF33
         and run["prepared_sha256"] == seal["prepared_sha256"] and run["initrd_sha256"] == seal["initrd_sha256"]
         and run["rgb_verification"]["cpu_producer"]["elf_sha256"] == original["sha256"] == proof["player_sha256"]
         and seal["bootanimation_sha256"] == original["sha256"] and seal["source"] == br.PREPARED
         and prepared["volumes"] == proof["volumes"] == br.metadata(volumes)
         and prepared["bundle_sha256"] == seal["bundle_sha256"] == proof["bundle_sha256"] == br.bundle_digest(volumes)
         and volumes[-1].path == OLD/br.IMAGE and volumes[-1].sha == proof["image_sha256"], "VM #33 identity")
    build = doc(TRIAL/"build.json", BUILD)
    pie = br.checked(TRIAL/"bootanimation", PLAYER)
    br.checked(TRIAL/"movie.c",build["generated_movie_sha256"])
    for prefix, sources in ((APP,build["original_sources"]), (FAST,build["source_sha256"])):
        for name,pin in sources.items():
            br.checked(prefix/name,pin)
    need(build["sha256"] == PLAYER != proof["player_sha256"] and build["vm33_build_sha256"] == br.PLAYER_BUILD
         and build["original_sources"] == original["sources"] and build["hardware"] == "bloodrose_virt"
         and build["guard_property"] == "ro.boot.hardware" and build["max_posts"] == 128
         and b"bloodrose_virt\0" in pie.read_bytes() and build["vm33_prepared_sha256"] == run["prepared_sha256"]
         and build["donor"] == original["donor"] | {"libcrypto.so":CRYPTO}
         and sorted(build["dependencies"]) == sorted(proof["needed"] + ["libcrypto.so"]), "Trial provenance")
    with TemporaryDirectory(dir=HERE) as tmp, br.readonly_erofs(OLD/br.IMAGE, Path(tmp)/"vm33") as mount:
        inv = br.load_tool("inventory_erofs").inventory(mount)
        need(inv["complete"] and not inv["hardlink_groups"] and inv["entries"] == proof["entries"]
             and len(inv["entries"]) == 6 and inv["entries"][br.NAME] == proof["metadata"], "Unexpected #33 inventory")
        br.checked(mount/br.NAME, original["sha256"])
    return proof, build


def symbols(file):
    desc = subprocess.check_output(["aarch64-linux-gnu-readelf","-hdW","--dyn-syms",file], text=True)
    need("AArch64" in desc and "ELF64" in desc, "Wrong ABI "+file.name)
    imports, exports = set(),set()
    for line in desc.splitlines():
        # Binutils marks the Bionic IFUNCs as OS-specific type 10 in this ELF.
        row = line.replace(" <OS specific>: 10 ", " IFUNC ").split()
        if len(row) < 8 or not row[0][:-1].isdigit() or row[4] not in ("GLOBAL","WEAK"):
            continue
        if row[6] == "UND":
            if row[4] == "GLOBAL":
                imports.add(row[7])
        elif row[5] in ("DEFAULT","PROTECTED"):
            exports.add(row[7].replace("@@", "@"))
            if "@@" in row[7]:
                exports.add(row[7].split("@@")[0])
    return desc, imports, exports


def abi(br, system, build, work):
    # Inspect the system actually mounted by the original builder, including the runtime APEX targets.
    apex = br.checked(system/"apex/com.android.runtime.apex", APEX)
    payload = work/"payload.img"
    with ZipFile(apex) as source, payload.open("xb") as writer:
        need(source.getinfo("apex_payload.img").file_size == 10653696, "Unexpected runtime size")
        with source.open("apex_payload.img") as data:
            while part := data.read(262144):
                writer.write(part)
    br.checked(payload, PAYLOAD)
    exports = {}
    for name, pin in BIONIC.items():
        part = "bin/" if name == "linker64" else "lib64/"
        rel = "/" + ("bin/" if name == "linker64" else "lib64/bionic/") + name
        need(os.readlink(system/part/name) == "/apex/com.android.runtime"+rel, "Unexpected runtime symlink")
        file = work/name
        with file.open("xb") as dst:
            subprocess.run(["debugfs","-R","cat "+rel,payload],stdout=dst,stderr=subprocess.PIPE,check=True)
        exports[name] = symbols(br.checked(file, pin))[2]
    for name in build["dependencies"]:
        if name == "libc.so":
            continue
        file = br.checked(system/"lib64"/name, build["donor"][name])
        desc, imports, exports[name] = symbols(file)
        need("Library soname: ["+name+"]" in desc, "Unexpected SONAME for "+name)
        if name == "libcrypto.so":
            crypto = re.findall(r"Shared library: \[(.*?)\]", desc)
            need(sorted(crypto) == ["libc.so","libdl.so","libm.so"] and
                 re.search(r"000000000011c140\s+160 FUNC\s+GLOBAL DEFAULT\s+\d+ SHA256$",desc,re.M),
                 "Unrecognized SHA256 or libcrypto dependencies")
            missing = imports - set().union(*(exports[k] for k in crypto))
            need(not missing, "Crypto imports not exported by runtime: "+repr(sorted(missing)))
            count = len(imports)
    desc, new, _ = symbols(TRIAL/"bootanimation")
    _, old, _ = symbols(APP/"native-01/bootanimation")
    need("BIND_NOW" in desc and new-old == {"SHA256"} and
         re.search(r"FUNC\s+GLOBAL DEFAULT\s+UND SHA256$", desc,re.M), "Unexpected PIE symbol delta")
    missing = new - set().union(*(exports[k] for k in build["dependencies"]))
    need(not missing, "Unavailable direct PIE imports: "+repr(sorted(missing)))
    return dict(scope="ELF symbols in sealed system and APEX. Runtime namespace resolution untested.",
                libcrypto_sha256=CRYPTO, crypto_needed=crypto, runtime_apex_sha256=APEX,
                runtime_payload_sha256=PAYLOAD, runtime_files=BIONIC, added_imports=sorted(new-old),
                removed_imports=sorted(old-new), matched_pie_strong_imports=len(new),
                matched_crypto_strong_imports=count, verified=True)


def compare33(old, new, build):
    for key in ("control_prepared_sha256", "control_manifest_sha256", "base_receipt_sha256", "baseline_sha256",
                "stock_player_sha256", "control_bundle_sha256", "replacement", "unchanged_surfaceflinger_sha256",
                "encoded_directory_bytes", "added_file", "identical_volumes", "comparison", "comparison_to_control"):
        need(old[key] == new[key], "Changed #31 comparison: "+key)
    expected = old["metadata"] | {"sha256":PLAYER, "size":build["bytes"]}
    need(old["entries"]["bootanimation"] == old["metadata"] and new["metadata"] == expected
         and new["entries"] == old["entries"] | {"bootanimation":expected}
         and new["player_sha256"] == PLAYER and new["player_build_sha256"] == BUILD
         and new["image_sha256"] != old["image_sha256"] and new["bundle_sha256"] != old["bundle_sha256"]
         and new["needed"] == sorted(old["needed"]+["libcrypto.so"]) == sorted(build["dependencies"])
         and new["volumes"] == old["volumes"] | {"private-graphics":{"bytes":new["image_bytes"],
                                                                  "sha256":new["image_sha256"]}},
         "Only the CPU player's content and length may differ from VM #33")
    return dict(verified=True, receipt_sha256=PROOF33, seal_sha256=SEAL33, run_sha256=RUN33,
                image_sha256=old["image_sha256"], bundle_sha256=old["bundle_sha256"],
                player_sha256=old["player_sha256"], player_bytes=old["player_bytes"],
                changed=["bootanimation"], added=[], removed=[], changed_fields=["size","sha256"],
                added_dependencies=["libcrypto.so"], exact_directory_sizes=True)


def build_fast(out, verify):
    need("microsoft" in os.uname().release.lower() and os.geteuid() == 0 and
         os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt"),
         "Use a private WSL mount namespace")
    need(out.absolute() == out.resolve() and out.absolute().parent == HERE and not out.is_symlink()
         and (out.is_dir() if verify else not out.exists()), "Use a fresh output under fast-verify/overlay or --verify")
    br = control_builder()
    old, build = control33(br)
    # All #31 reference, comparison, tar, mkfs, fsck and mounted checks still run, in this module instance only.
    original_reference, original_json = br.reference, br.json_bytes
    additions = {}

    def reference(inv, mount):
        result = original_reference(inv,mount)
        with TemporaryDirectory(dir=HERE) as tmp:
            additions["provider_check"] = abi(br, mount/"system", build, Path(tmp))
        return result

    def json_bytes(record):
        if "vm_only" in record:
            need(additions["provider_check"]["verified"], "ABI check missing")
            result = compare33(old,record,build)
            record = record | additions | dict(comparison_to_vm33=result, builder_sha256=BUILDER,
                scope="Diskless VM only. #31 plus a CPU player. Relative to #33 only bootanimation changed.")
        return original_json(record)

    br.HERE, br.PLAYER, br.PLAYER_BUILD = HERE, TRIAL/"bootanimation", BUILD
    br.reference, br.json_bytes = reference, json_bytes
    br.run(out.absolute(), PLAYER, BUILD, verify)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, default=HERE/"image-01")
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    build_fast(args.output, args.verify)
