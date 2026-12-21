"""Read a ColorOS preflight, package one observation arm, or receive its CDC evidence."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PHASE_LAUNCHER = ROOT / "drm-phase-cost-01/launcher-01"
PHASE_COMPILE = "aead6f2549a0ee1f026a4ef0d253a2f015545af425bba9e2bacbe121524cae37"
PHASE_VECTOR = (
    ROOT / "drm-phase-cost-01/launcher-vector-01",
    "167b6eb9734f627af754fa6ad4813bb1210ef7b99659ac9a959f1972ca2308e1",
    HERE / "graphics-vector-01/manifest.json",
    "3961c2a8a61fbeee75827f843deea797cd2c797be5e36a22c7277d90b32bb6f2",
)
sys.path.insert(0,str(ROOT/"tools"))
import prepare_hmi_trial as target


def preflight(run, reader=target.read, utc=None):
    if reader("get-serialno") != target.SERIAL:
        raise ValueError("Expected the selected Oppo")
    expected={"ro.product.model":"CPH2205","ro.product.manufacturer":"OPPO","sys.boot_completed":"1",
              "ro.bootmode":"normal","ro.build.version.release":"13","ro.build.version.ota":target.OTA}
    if any(reader("shell","getprop",key)!=value for key,value in expected.items()) or reader("shell","uname","-r")!="4.19.191+":
        raise ValueError("Expected the selected Oppo in normal ColorOS F.72")
    battery=reader("shell","dumpsys","battery")
    level=re.findall(r"(?m)^\s*level:\s*(\d+)\s*$",battery)
    scale=re.findall(r"(?m)^\s*scale:\s*(\d+)\s*$",battery)
    if len(level)!=1 or scale!=["100"] or not 20<=int(level[0])<=100:
        raise ValueError("Invalid ColorOS battery observation")
    stamp=(utc or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    observed={"battery_percent":int(level[0]),"serial":target.SERIAL,"model":"CPH2205",
              "normal_boot_completed":1,"observed_utc":stamp}
    run.mkdir(exist_ok=True)
    with (run/"preflight.json").open("x",encoding="utf-8") as out:
        json.dump(observed,out,indent=2)
        out.write("\n")
    return {"model":"CPH2205","observed_utc":stamp,"battery_percent":int(level[0])}


def profile(arm):
    from package_pair import ARMS, POLICY_SHA
    if arm == "ui-user0":
        data = ROOT / "physical-ui-preview-01/launcher-user0-01"
        return (data, "a697041b834bf8a1161afb708df9d4af23b6b95492607cbf07cd5ac1892c51b5",
                data / "manifest.json", "f2c7b183617a59ccb20df3f9d20ab9005cd637c25e7447bd8d35e96db4060784", POLICY_SHA)
    if arm == "ui-location":
        data = ROOT / "physical-ui-preview-01/launcher-location-01"
        return (data, "f4d3253f24d9dc61c71344fe5cf640f0b39055a22e8e8cb2638f832cf99d4eeb",
                data / "manifest.json", "f2c7b183617a59ccb20df3f9d20ab9005cd637c25e7447bd8d35e96db4060784", POLICY_SHA)
    if arm == "ui-radio":
        data = ROOT / "physical-ui-preview-01/launcher-radio-01"
        return (data, "b17e7c8c14901d40a0f8b2f338d73760e98a5b0656110a49b1568e6a0d091e8f",
                data / "manifest.json", "1f3b086e9f248597acc61e52f160382b44c9b8015fae16412d477285edc8ad1e", POLICY_SHA)
    if arm == "ui-env":
        data = ROOT / "physical-ui-preview-01/launcher-env-01"
        return (data, "d39bee528c8e3ef543e67ec7fb09011955db93c528c5e5d23cf39b8975eec6b2",
                data / "manifest.json", "207d8552818b9ee84529e7043f483b8c63b2b8910e2882ce30db18eee78f5e6b", POLICY_SHA)
    if arm == "ui-mirror":
        data = ROOT / "physical-ui-preview-01/launcher-mirror-01"
        return (data, "8a181440aa689b483b5e2e08c01c936e5c415db2a8fdeb6b925c8452f7dfae3b",
                data / "manifest.json", "207d8552818b9ee84529e7043f483b8c63b2b8910e2882ce30db18eee78f5e6b", POLICY_SHA)
    if arm == "ui-heap":
        data = ROOT / "physical-ui-preview-01/launcher-heap-01"
        return (data, "0df681ba3dcd3a30e97d6b30665470107e5e5c71240afed929ddd46c5494569a",
                data / "manifest.json", "207d8552818b9ee84529e7043f483b8c63b2b8910e2882ce30db18eee78f5e6b", POLICY_SHA)
    if arm == "ui-preview":
        data = ROOT / "physical-ui-preview-01/launcher-01"
        return (data, "5fe4ff80c688f7ca3843c17f53ef64f5c44136c3b766ab1f59f84af6e964b861",
                data / "manifest.json", "207d8552818b9ee84529e7043f483b8c63b2b8910e2882ce30db18eee78f5e6b", POLICY_SHA)
    if arm == "movie-pack":
        data = ROOT / "bootanimation-cpu-pipeline-01/packed-launcher-01"
        return (data, "e79f1183ce51778903ed94fc67c4cd6c765014a57502f2841148d935f65d26ed",
                data / "manifest.json", "b1f2c4e8e0e55ecf571eb93d70a617ad9016d544d143bc592f48d26c321ff78a", POLICY_SHA)
    if arm == "movie-player":
        data = ROOT / "bootanimation-cpu-pipeline-01"
        return (data / "launcher-01", "491d4e0fe20f77bd3b285415fc915143549f392bd7e7ad18cdc2061f73104bc3",
                data / "device-overlay/image-01/manifest.json",
                "c81377c39adc4396833abbe95cc67461cf17dac699de01ada95fab9c1e529f33", POLICY_SHA)
    if arm == "movie-sched":
        return (ROOT / "drm-cpu-observer-01/launcher-01",
                "48691993316b04f034dd4dffcb46e128b16fffff533a2eaa150a7dd858c9a37f",
                *PHASE_VECTOR[2:], POLICY_SHA)
    if arm == "movie-cpu":
        return (ROOT / "android-cpu-groups-01/launcher-01",
                "1a42f34191cf2202b518c2ff8471b7bfce6610a6c6c28eb2d8b1e29316c23d83",
                *PHASE_VECTOR[2:], POLICY_SHA)
    if arm == "movie-vector":
        return (ROOT / "drm-movie-observer-01/launcher-01",
                "e2affaebae790ee0cd060cfeebb14e0719baf75bb2790694ca9728a3e7fcbf55",
                *PHASE_VECTOR[2:], POLICY_SHA)
    if arm == "opaque-early":
        return (ROOT / "bootanimation-early-decode-01/launcher-01",
                "ed8410672fcac0e28d071d6aebe680b3494263012c429562b1985a2dbdfaf0c8",
                ROOT / "bootanimation-early-media-01/media-01/manifest.json",
                "1dfea4c9d462b478b1bb89f7506cdd4419303489a86a6a2bb52c7457c15adbaf", POLICY_SHA)
    if arm == "opaque-vector":
        return (ROOT / "drm-opaque-copy-01/launcher-01",
                "1d125a911ee54060ecd114e93964b8ffbdee90cee4a9d467284744ac854c1e72",
                *PHASE_VECTOR[2:], POLICY_SHA)
    if arm == "phase-vector":
        return (*PHASE_VECTOR, POLICY_SHA)
    if arm == "phase":
        _, manifest, manifest_sha = ARMS["pool-fixed"]
        return PHASE_LAUNCHER, PHASE_COMPILE, manifest, manifest_sha, POLICY_SHA
    pin,manifest,manifest_sha=ARMS[arm]
    return HERE/f"launcher-{arm}-01",pin,manifest,manifest_sha,POLICY_SHA


def pack(run,arm,utc=None):
    compiled,compile_sha,manifest,manifest_sha,policy_sha=profile(arm)
    from prepare_assets import assemble, read_host_preflight
    from pack_recovery import package
    from package_pair import verify_takeover_image, verify_ram14_preflight, write
    observed=run/"preflight.json"
    _,when=read_host_preflight(observed)
    age=((utc or datetime.now(timezone.utc))-when).total_seconds()
    if not 0<=age<=120: raise ValueError("Preflight must be an actual ColorOS observation at most 120 seconds old")
    output=run/"package"
    if output.exists(): raise ValueError("Package already exists")
    with TemporaryDirectory(dir=run,prefix=".pack-") as work:
        tmp=Path(work)
        assets,params=assemble(SimpleNamespace(compile=compiled,compile_sha256=compile_sha,
            policy=HERE/"policy-01/cadence.policy30",host_preflight=observed,tmpfs_rootfs=True),tmp/"inputs")
        expected_kernel = {"phase": 19, "phase-vector": 19, "opaque-vector": 20, "opaque-early": 20,
                           "movie-vector": 21, "movie-cpu": 21, "movie-sched": 22, "movie-player": 22,
                           "movie-pack": 22, "ui-preview": 22, "ui-heap": 22, "ui-mirror": 22,
                           "ui-env": 22, "ui-radio": 22, "ui-location": 22, "ui-user0": 22}.get(arm, 18)
        if params.kernel_build != expected_kernel or assets["policy_sha256"] != policy_sha:
            raise ValueError("Unexpected paired policy or launcher")
        stage=tmp/"package"
        stage.mkdir()
        params.verify_only=False
        build=package(params,stage)
        raw=(stage/"recovery.img").read_bytes()
        verify_ram14_preflight(raw,json.loads(observed.read_bytes()))
        verify_takeover_image(raw,build)
        if sha256(raw).hexdigest()!=build["candidate_sha256"]: raise ValueError("Packaged image digest differs")
        build_sha=write(stage/"build.json",build)
        summary={"arm":arm,"candidate_sha256":build["candidate_sha256"],"kernel_sha256":build["kernel_sha256"],
                 "policy_sha256":policy_sha,"build_sha256":build_sha,"compile_receipt_sha256":compile_sha,
                 "volume_manifest_sha256":manifest_sha,"manifest":manifest.relative_to(ROOT).as_posix()}
        write(stage/"pack-summary.json",summary)
        stage.rename(output)
    return summary


def collect(run):
    if sys.platform == "win32":
        sys.path.insert(0, str(ROOT / "python-deps"))
    from capture import main as receive_run
    summary=json.loads((run/"package/pack-summary.json").read_bytes())
    compiled,compile_sha,manifest,manifest_sha,policy_sha=profile(summary["arm"])
    raw=(run/"package/build.json").read_bytes()
    if (sha256(raw).hexdigest()!=summary["build_sha256"] or summary["compile_receipt_sha256"]!=compile_sha or
            summary["volume_manifest_sha256"]!=manifest_sha or summary["policy_sha256"]!=policy_sha):
        raise ValueError("Package receipt differs from the selected compiled A/B arm")
    return receive_run(SimpleNamespace(manifest=manifest, manifest_sha256=manifest_sha, compile=compiled/"compile.json",
        compile_sha256=compile_sha, recovery_build=run/"package/build.json",
        recovery_build_sha256=summary["build_sha256"],host_preflight=run/"preflight.json",output=run/"capture"))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    for mode in ("preflight","pack","capture"):
        p=sub.add_parser(mode)
        p.add_argument("--run",type=Path,required=True)
        if mode == "pack":
            from package_pair import ARMS
            p.add_argument("--arm", choices=(*ARMS, "phase", "phase-vector", "opaque-vector", "opaque-early",
                                             "movie-vector", "movie-cpu", "movie-sched", "movie-player",
                                             "movie-pack", "ui-preview", "ui-heap", "ui-mirror",
                                             "ui-env", "ui-radio", "ui-location", "ui-user0"), required=True)
    args=parser.parse_args()
    run=args.run.resolve()
    if run==ROOT or not run.is_relative_to(ROOT) or not run.parent.is_dir():
        parser.error("Use a local run directory under BloodRose")
    if args.mode=="preflight":
        print(json.dumps(preflight(run)))
    elif args.mode=="pack":
        print(json.dumps(pack(run,args.arm)))
    else:
        raise SystemExit(collect(run))
