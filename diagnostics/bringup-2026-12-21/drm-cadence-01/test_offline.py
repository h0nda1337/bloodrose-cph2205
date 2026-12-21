"""Exercise Android's compiled observer logic and the host decoder without devices."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time

from capture import panel
from compare import compare
from receive import BEGIN, Decoder, receive

HERE=Path(__file__).resolve().parent


def expect_bad(lines):
    d=Decoder()
    try:
        for raw in lines: d.take(raw)
    except ValueError:
        return
    raise AssertionError(lines)


def tests(out):
    ready=b"BRCAD/1 ENFORCING from_ns=100\n"
    stream=[BEGIN,ready]
    invalid=[[b"BRCAD/1 INVALID\n"], [BEGIN,BEGIN], stream+[ready], stream+[b"BRCAD/1 S 1 2\n"],
             stream+[b"BRCAD/1 S 0 5 4\n"], stream+[b"BRCAD/1 S 0 2 2\n"],
             stream+[b"BRCAD/1 S 0 18446744073709551616\n"], stream+[b"BRCAD/1 S 0 -4\n"],
             stream+[b"BRCAD/1 S 0 8\n",b"BRCAD/1 END reason=full count=128\n"],
             stream+[b"BRCAD/1 S 0 8\n",b"BRCAD/1 END reason=deadline count=2\n"],
             [BEGIN,b"BRCAD/1 S 0 8\n"], stream+[b"BRCAD/1 ENFORCING from_ns=0\n"],
             stream+[b"BRCAD/1 S 0 "+b" ".join(str(i).encode() for i in range(1,130))+b"\n"]]
    for trace in invalid: expect_bad(trace)
    outcomes={}
    with TemporaryDirectory(prefix="br-cadence-fixture-") as temp:
        tmp=Path(temp)
        executable=tmp/"observer"
        subprocess.run(["cc","-std=c11","-O2","-Wall","-Wextra","-Werror","-Wno-unused-function",
                        HERE/"test_observer.c","-o",executable],check=True)
        for mode in ("full","partial","reset","permissive","label"):
            host, peer = socket.socketpair()
            with host, peer, (tmp/(mode+".jsonl")).open("w+") as log:
                host.settimeout(5)
                child=subprocess.Popen([executable,mode,str(peer.fileno()),tmp/"attr",tmp/"policy"],
                                       pass_fds=(peer.fileno(),))
                with host.makefile("rb",buffering=0) as link:
                    ok=receive(link,log,time.monotonic()+7)
                assert child.wait(timeout=3)==0
                log.seek(0)
                events=list(map(json.loads,log))
                assert events[0]["event"]=="begin"
                terminal=events[-1]
                assert terminal["event"]=="end"
                wanted={"full":"full","partial":"deadline","reset":"sequence","permissive":"enforcing","label":"label"}[mode]
                assert terminal["reason"]==wanted and ok==(mode in ("full","partial"))
                if ok:
                    stats=terminal["statistics"]
                    expected=(128 if mode=="full" else 14)-4
                    assert stats["valid_updates"]==expected and stats["intervals"]==expected-1
                    assert stats["p95_interval_ms"]==25 and stats["simpledrm_updates_per_second"]==40
                    assert stats["intervals_over_30hz_budget"]==0
                outcomes[mode]=terminal["reason"]
        for mode in ("full","partial"):
            case=tmp/mode
            case.mkdir()
            (case/"cadence.jsonl").write_bytes((tmp/(mode+".jsonl")).read_bytes())
            volumes={name:"a"*64 for name in ("system","system-ext","bootmedia","graphics","private-graphics")}
            if mode=="partial": volumes["graphics"]="b"*64
            metadata={"staged":True,"measurable":True,"kernel_sha256":"c"*64,"policy_sha256":"d"*64,"volume_sha256":volumes}
            (case/"run.json").write_text(json.dumps(metadata))
        paired=compare(tmp/"full",tmp/"partial")
        assert paired["common_observed_updates"]==10 and paired["candidate"]["intervals"]==9
        metadata["kernel_sha256"]="e"*64
        (tmp/"partial/run.json").write_text(json.dumps(metadata))
        try:
            compare(tmp/"full",tmp/"partial")
        except ValueError:
            pass
        else:
            raise AssertionError("accepted different kernels")
        # The #18 collector consumes the genuine prior driver's recorded state
        # using the new kernel header. Its numeric state follows the same ABI.
        trace=HERE.parent/"physical-kernel17-display-handoff-01/display-handoff.jsonl"
        state=next(row["raw"] for row in map(json.loads,trace.read_text().splitlines()) if row["event"]=="driver_state")
        class Replay:
            def __init__(self):
                self.rx=BytesIO(b"BRDISPLAY/2 BEGIN kernel=18\nBRDISPLAY/2 STATE "+state.encode()+b"\nBRDISPLAY/2 CONTINUE\n")
                self.tx=BytesIO()
            def read(self,n): return self.rx.read(n)
            def write(self,b): return self.tx.write(b)
        link=Replay()
        with (tmp/"display.jsonl").open("w") as evidence:
            assert panel(link,evidence) and link.tx.getvalue()==b"BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n"
        receipts={"policy":HERE/"policy-01/verification.json","kernel_object":HERE/"kernel-object-01/compile.json",
                  "physical_launcher":HERE/"launcher-baseline-01/compile.json"}
        proof={"scope":"offline synthetic streams and historical handoff replay", "passed":True,
               "malformed_traces_rejected":len(invalid),"observer_cases":outcomes,
               "post_enforcement_filter_verified":True,"synthetic_rate_only":True,
               "paired_equal_sample_counts":True,"mixed_kernel_comparison_rejected":True,
               "receipt_sha256":{k:sha256(p.read_bytes()).hexdigest() for k,p in receipts.items()},
               "phone_used":False,"guest_started":False}
        with out.open("x") as f: json.dump(proof,f,indent=2); f.write("\n")
        print(json.dumps(proof,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    tests(p.parse_args().output)
