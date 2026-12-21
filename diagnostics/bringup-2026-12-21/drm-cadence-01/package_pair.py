"""Create and compare two offline recovery fixtures using a historical #17 preflight."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from launcher import BASE, BASE_MANIFEST, HERE, ROOT, POLICY_SHA, read_pinned
from transport import load_pins
from prepare_assets import assemble
from pack_recovery import AndroidV2, RAM_KERNELS, inflate_ramdisk, package, parse_newc
sys.path.insert(0, str(ROOT / "tools"))
from install_recovery_trial import verify_ram14_preflight, verify_takeover_image

KERNEL = ROOT / "kernel-build/kernel18-display-cadence-01"
KERNEL_SHA = "2099b0502607bd4049036f057c88cab445fc1948426844409e8fbd0aea408ece"
PREFLIGHT = ROOT / "physical-kernel17-callback-compat-01/preflight.json"
PREFLIGHT_SHA = "38108445e3b380880ceed6a747449c2614683255b148996e782376cf7dce5c16"
ARMS = {
    "baseline": ("bd4c44efb22a08189219a79b844fdee16a686f2c4c0daed66bb99cb1b4ff192e", BASE/"manifest.json", BASE_MANIFEST),
    "fast": ("ba91f0d843e8521876452ccbba2a290f5753b137da6f74f93bfe64aaa0c8184a", HERE/"graphics-fast-01/manifest.json",
             "292595712f506c53fa93192fbc3aede9cc03ac8b64b660cb950077cf1d33d340"),
    "pool": ("f5c27575d1bf3a51a2763b0d8e3eb00758e50cc3274cbaf260ea896a11636da2", HERE/"graphics-pool-01/manifest.json",
             "e180ad6ebc72a0229b21f55315d67d32e21ebdefce9bc67e527e0ffdd8fe3eb6"),
    "pool-fixed": (
        "5f41201fe4d6cfd740bca51cd9ff3cb16e1b684bf8ca4db09ee9324900e2535f",
        HERE / "graphics-pool-fixed-01/manifest.json",
        "d135af2d32c2a04f0bee698b83a808b846937371367e1517b20d62f00b2b78d2",
    ),
}


def sha(data):
    return sha256(data).hexdigest()


def write(path, data):
    encoded = (json.dumps(data, indent=2) + "\n").encode("ascii")
    path.write_bytes(encoded)
    return sha(encoded)


def verify(out,arms=("baseline","fast")):
    if out.exists() or out.parent != HERE:
        raise ValueError("Choose a fresh fixture directory next to the script")
    profile = RAM_KERNELS[18]
    verified = json.loads(read_pinned(KERNEL/"verification.json",
                                       "b6f6117f163e491b8047aec9411bb895446a8d2c186c28e27cd8e957d03cf712"))
    if (profile.image != KERNEL/"Image" or profile.sha256 != KERNEL_SHA or
            verified["files"]["Image"]["sha256"] != KERNEL_SHA or verified["config_symbol_delta"]):
        raise ValueError("Kernel, packer profile or #17 configuration differs")
    kernel = read_pinned(profile.image, KERNEL_SHA)
    if b"bloodrose_recovery_cadence" not in kernel or b"#18 SMP " not in kernel:
        raise ValueError("Linked kernel does not identify as the instrumented build")
    symbols = {line.split()[-1] for line in (KERNEL/"System.map").read_text().splitlines()}
    if not {"br_cadence_show","br_cadence_ns","simpledrm_primary_plane_helper_atomic_update"}.issubset(symbols):
        raise ValueError("Cadence implementation missing from the linked kernel")
    historical = json.loads(read_pinned(PREFLIGHT, PREFLIGHT_SHA))
    policy = read_pinned(HERE/"policy-01/cadence.policy30", POLICY_SHA)
    snapshot = {}
    with TemporaryDirectory(prefix=".ab-", dir=HERE) as tmp:
        tmp = Path(tmp)
        stage = tmp/"checked"
        stage.mkdir()
        for arm in arms:
            compile_sha,manifest,manifest_sha=ARMS[arm]
            compiled = HERE/f"launcher-{arm}-01"
            launcher_receipt = json.loads(read_pinned(compiled/"compile.json",compile_sha))
            inputs = load_pins(manifest,manifest_sha,compiled/"compile.json",compile_sha)
            args = SimpleNamespace(compile=compiled, compile_sha256=compile_sha, policy=HERE/"policy-01/cadence.policy30",
                                   host_preflight=PREFLIGHT, tmpfs_rootfs=True)
            dst = stage/arm
            dst.mkdir()
            assembly, pack_args = assemble(args,tmp/f"assembly-{arm}")
            if (pack_args.kernel_build != 18 or assembly["policy_sha256"] != POLICY_SHA or
                    launcher_receipt["display_report"]["cadence_protocol"] != "BRCAD/1"):
                raise ValueError(f"{arm}: observation components mismatch")
            pack_args.verify_only = False
            result = package(pack_args,dst)
            fixture = dst/"recovery.fixture.img"
            (dst/"recovery.img").rename(fixture)
            raw = fixture.read_bytes()
            if sha(raw) != result["candidate_sha256"] or result["kernel_sha256"] != KERNEL_SHA:
                raise ValueError(f"{arm}: recovery identity mismatch")
            verify_ram14_preflight(raw,historical)
            verify_takeover_image(raw,result)
            parsed = AndroidV2(raw)
            entries = {entry.name:entry for entry in parse_newc(inflate_ramdisk(parsed.components["ramdisk"]))}
            expected_pin = (compiled/"provisional-self.pin").read_bytes()
            if (entries["fixtures/self.pin"].data != expected_pin or entries["fixtures/policy.bin"].data != policy or
                    entries["init"].data != read_pinned(compiled/launcher_receipt["binary"],launcher_receipt["elf_sha256"]) or
                    not all(v.sha.encode() in entries["init"].data for v in inputs)):
                raise ValueError(f"{arm}: extracted CPIO differs from the selected launcher, policy or BRVOL pins")
            result.update(fixture_only=True, fixture_filename=fixture.name, host_preflight_file_sha256=PREFLIGHT_SHA,
                          transport_manifest_sha256=manifest_sha, launcher_compile_sha256=compile_sha)
            proof_sha = write(dst/"build.json",result)
            snapshot[arm] = {"build_sha256":proof_sha, "recovery_sha256":sha(raw), "image_bytes":len(raw),
                             "cpio":{n:sha(item.data) for n,item in entries.items()},
                             "modes":{n:item.fields[1] for n,item in entries.items()},
                             "sections":{n:sha(data) for n,data in parsed.components.items()},
                             "header":parsed.header, "protected_sections":result["inherited_sections"],
                             "cmdline_delta":result["cmdline_delta"], "volume_sha256":{v.name:v.sha for v in inputs},
                             "stage_one_files":launcher_receipt["pinned_source_sha256"]}
        a,b=snapshot.values()
        def changed(group):
            if a[group].keys()!=b[group].keys(): raise ValueError(f"A/B keys differ for {group}")
            return sorted(n for n in a[group] if a[group][n]!=b[group][n])
        if (changed("cpio") != ["fixtures/self.pin","init"] or changed("modes") or
                changed("sections") != ["ramdisk"] or changed("volume_sha256") != ["graphics"] or
                changed("stage_one_files") != ["volume_pins.h"] or a["cmdline_delta"] != b["cmdline_delta"] or
                a["protected_sections"] != b["protected_sections"]):
            raise ValueError("Unexpected A/B package difference")
        proof={"scope":"offline rehearsal; historical preflight, recovery.fixture.img files",
               "kernel_sha256":KERNEL_SHA,"policy_sha256":POLICY_SHA,"kernel_config_sha256":verified["base_config_sha256"],
               "kernel_build":18,"linked_source_sha256":verified["files"]["simpledrm.c"]["sha256"],
               **{f"{arm}_manifest_sha256":ARMS[arm][2] for arm in arms},
               "only_changed_recovery_section":"ramdisk", "changed_cpio_members":changed("cpio"),
               "differing_stage_one_source":changed("stage_one_files"),"changed_android_volume":changed("volume_sha256"),
               "same_ramdisk_modes":True,"preserved_kernel_dtb_dtbo":True,"stock_avb_properties_verified":True,
               "verified_by_offline_installer_checks":True, "phone_used":False, "vm_started":False,
               "arms":{name:{k:v[k] for k in ("build_sha256","recovery_sha256","image_bytes","volume_sha256")}
                       for name,v in snapshot.items()}}
        write(stage/"verification.json",proof)
        stage.rename(out)
    print(json.dumps(proof,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--arms",nargs=2,choices=tuple(ARMS),default=("baseline","fast"))
    args=p.parse_args()
    if args.arms[0]==args.arms[1]: p.error("Choose distinct arms")
    verify(args.output.resolve(),args.arms)
