"""Run the C phone workflow with a synthetic ADB reader and CDC peer at the fixture clock."""
from datetime import datetime, timedelta
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
CADENCE=HERE.parent/"drm-cadence-01"
sys.path.insert(0,str(CADENCE))
import prepare_run
import capture
from package_pair import PREFLIGHT
from receive import BEGIN


def main(output):
    old=json.loads(PREFLIGHT.read_bytes())
    moment=datetime.fromisoformat(old["observed_utc"].replace("Z","+00:00"))
    def adb(*args):
        if args==("get-serialno",): return prepare_run.target.SERIAL
        if args==("shell","uname","-r"): return "4.19.191+"
        if args==("shell","dumpsys","battery"): return f'level: {old["battery_percent"]}\nscale: 100\n'
        if args[:2]==("shell","getprop"):
            return {"ro.product.model":"CPH2205","ro.product.manufacturer":"OPPO","sys.boot_completed":"1",
                    "ro.bootmode":"normal","ro.build.version.release":"13","ro.build.version.ota":prepare_run.target.OTA}[args[2]]
        raise ValueError("Unexpected ADB probe")

    class Link:
        def __init__(self):
            self.rx=BytesIO(b"BRDISPLAY/2 BEGIN kernel=18\nBRDISPLAY/2 STATE outcome=applied-stable\nBRDISPLAY/2 CONTINUE\n"+
                            BEGIN+b"BRCAD/1 ENFORCING from_ns=100\nBRCAD/1 S 0 100 150 200\nBRCAD/1 END reason=deadline count=3\n")
            self.tx=BytesIO()
        def read(self,n): return self.rx.read(n)
        def write(self,data): return self.tx.write(data)

    def stage(preflight,volumes,after_staged):
        assert json.loads(preflight.read_bytes())==old and len(volumes)==5
        tty=Link()
        after_staged(tty,{"marker":"offline synthetic STAGED","staged":True})
        assert not tty.rx.read() and tty.tx.getvalue()==b"BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n"
        return {"staged":True}

    with TemporaryDirectory(prefix=".c-verify-",dir=CADENCE) as temp:
        run=Path(temp)/"case"
        prepare_run.preflight(run,reader=adb,utc=moment)
        assert json.loads((run/"preflight.json").read_bytes())==old
        try:
            prepare_run.pack(run,"pool",utc=moment+timedelta(seconds=121))
        except ValueError as exc:
            if "120 seconds" not in str(exc): raise
        else:
            raise ValueError("Stale ColorOS capture accepted")
        packed=prepare_run.pack(run,"pool",utc=moment)
        fixture=json.loads((CADENCE/"bc-fixture-01/verification.json").read_bytes())["arms"]["pool"]
        assert packed["candidate_sha256"]==fixture["recovery_sha256"]
        with patch.object(capture,"capture_staged",stage):
            assert not prepare_run.collect(run)
        report=json.loads((run/"capture/run.json").read_bytes())
        evidence=list(map(json.loads,(run/"capture/cadence.jsonl").read_text().splitlines()))
        assert report["measurable"] and evidence[-1]["statistics"]["valid_updates"]==3
        proof={"arm":"pool","mock_adb_preflight":True,"rejected_preflight_older_than_120s":True,
               "mock_cdc_handoff_and_samples":True,"historical_fixture_raw_match":True,
               "synthetic_observation_only":True,"kernel_sha256":packed["kernel_sha256"],
               "fixture_sha256":packed["candidate_sha256"],"manifest_sha256":report["manifest_sha256"],
               "compile_sha256":report["compile_sha256"],"policy_sha256":report["policy_sha256"]}
    with output.open("x") as out: json.dump(proof,out,indent=2);out.write("\n")
    print("Offline preflight, real package, mocked post-STAGED capture verified.")


if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    main(p.parse_args().output)
