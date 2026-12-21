"""In-memory parser fixtures plus optional read-only playback of real #28 screenshots."""
from pathlib import Path
import json
import os
import unittest
from unittest.mock import patch

import verify_cpu as v

ROOT=Path(__file__).resolve().parents[2]
STOCK=ROOT/"recovery-volume-bundle-01/handoff/ram14/candidate-28-cpu-profiles"
ELF=Path(__file__).resolve().parents[1]/"native-01/bootanimation"
PIN="cc15891a4c90dcb0711f6718ab5dea63e60d445ca9a552445e67d77b4f8b1098"


def log(message,pid=115):
    return f"12-13 06:03:12.998   {pid}   {pid} I BloodRoseCPU: BRPLAYER/1 {message}"


def fixture(count=10):
    lines=[
        "[ 10.1][ T216] sched_process_exec: filename=/system/bin/surfaceflinger pid=216 old_pid=216",
        "[ 11.2][ T60] init: ... started service 'bootanim' has pid 115",
        "[ 12.3][ T252] sched_process_exec: filename=/system/bin/bootanimation pid=252 old_pid=252",
        log("stage=start"),log("stage=window w=1080 h=2400 fmt=2"),
        '[ 13.4][ T203] br_simpledrm_update: (simpledrm_primary_plane_helper_atomic_update+0x0/0x15c) task="binder:67_2"']
    for n in range(count):
        base=n*40_000_000
        due=(base-40_000_000+4+33_333_333+int(n%3==0)) if n else 0
        lines.append(log(f"n={n} id={v.numeric_id(n)} ns={base+1},{base+2},{due},{base+4},{base+5}"))
    return "\n".join(lines)


class CPU(unittest.TestCase):
    def test_binary_pin(self):
        self.assertEqual(v.bind_producer(ELF,PIN)["elf_sha256"],PIN)
        with self.assertRaises(ValueError):
            v.bind_producer(ELF,"0"*64)

    def test_pid_namespace_and_timing(self):
        ok=v.nested_runtime(fixture())
        self.assertTrue(ok["passed"])
        self.assertEqual(ok["kernel_bootanim_exec_pids"],["252"])
        self.assertEqual(ok["android_init_bootanim_service_pids"],["115"])
        self.assertEqual(ok["events"][0]["ns"],(1,2,0,4,5))
        self.assertEqual(ok["post_count"],10)
        self.assertFalse(v.nested_runtime(fixture(9))["passed"])

    def test_negative_cases(self):
        original=fixture()
        for bad in [original.replace("has pid 115","has pid 252"),
                    original.replace("pid=252 old_pid=252","pid=252 old_pid=999"),
                    original.replace("stage=start","stage=missing"),
                    original.replace("BloodRoseCPU:","BootAnimation:"),
                    original.replace("w=1080","w=720"),
                    original.replace("br_simpledrm_update:","inactive:"),
                    original.replace("n=0 id=0","n=0 id=1"),
                    original.replace("ns=1,2,0,4,5","ns=2,1,0,4,5"),
                    original+"\n"+original.splitlines()[1],
                    original+"\n"+log("n=0 id=0 ns=1,2,0,4,6"),
                    original+"\n"+log("stage=exit result=71"),
                    original+"\n"+log("stage=start",999)]:
            with self.subTest(record=bad[:72]):
                self.assertFalse(v.nested_runtime(bad)["passed"])

    def test_duplicated_and_torn_console(self):
        message=fixture()
        replay="\n".join(message.splitlines()[3:])
        changed=message.replace("ns=1,2,0,4,5","ns=1,2,0,4,5[ 14.0][ T52] task_rename: ...")
        observed=v.nested_runtime(changed+"\n"+replay+"\n"+log("n=14 id=14 ns=1,2,0,"))
        self.assertTrue(observed["passed"])
        self.assertEqual(observed["post_count"],10)
        self.assertEqual(observed["incomplete_post_lines"],1)

    def test_movie_order(self):
        self.assertEqual([v.numeric_id(n) for n in [0,60,61,62,63,101,102,103,104]],[0,60,100,101,61,99,100,101,61])
        self.assertTrue(v.nested_runtime(fixture(128))["passed"])

    def test_correlation(self):
        runtime=v.nested_runtime(fixture())
        refs={str(i):i for i in range(12)}
        with patch.object(v,"_frame_map",return_value=refs):
            self.assertFalse(v.capture_ready(fixture(),set(list(refs)[1:])))
            self.assertTrue(v.capture_ready(fixture(),set(refs)))
        self.assertEqual(len(v.correlate(runtime,list(refs),refs)),10)
        self.assertEqual(len(v.correlate(runtime,list(reversed(refs)),refs)),1)
        self.assertEqual(len(v.correlate(runtime,["1"]*15,refs)),1)

    def test_negative_real_console(self):
        raw=(STOCK/"guest-console.log").read_bytes()
        result=v.nested_runtime(raw.decode(errors="replace"))
        self.assertEqual(result["android_init_bootanim_service_pids"],["115"])
        self.assertEqual(result["kernel_bootanim_exec_pids"],["252"])
        self.assertFalse(result["passed"])

    def test_runner_contract_in_memory(self):
        class Fixture:
            @staticmethod
            def read_bytes():
                return fixture().encode()
        v.bind_producer(ELF,PIN)
        refs={str(i):i for i in range(10)}
        panel=dict(passed=False,android_runtime=dict(passed=False),simpledrm_update_traced=True,
                   forward_motion_observed=True,exact_distinct_movie_frames=10,
                   captures=[dict(rgb_sha256=r,exact_panel_match=True) for r in refs])
        with (patch.object(v,"Path",lambda path:path),patch.object(v,"verify_cover",return_value=panel),
              patch.object(v,"_frame_map",return_value=refs)):
            result=v.verify_rgb([],Fixture(),True,True)
            self.assertTrue(result["passed"])
            self.assertFalse(result["android_runtime"]["passed"])
            self.assertEqual(result["correlated_exact_count"],10)
            panel["captures"].reverse()
            self.assertFalse(v.verify_rgb([],Fixture(),True,True)["passed"])

    @unittest.skipUnless(os.environ.get("BR_CHECK_STOCK_RGB")=="1","Optional slow stock RGB control in WSL")
    def test_negative_replay(self):
        # Existing #28 data are never copied, annotated or amended.
        v.bind_producer(ELF,PIN)
        captures=sorted(STOCK.glob("bootanimation-*.ppm"),key=lambda p:int(p.stem.split("-")[-1]))
        result=v.verify_rgb(captures,STOCK/"guest-console.log",True,True)
        self.assertEqual(len(v._frame_map()),102)
        self.assertEqual(result["exact_distinct_movie_frames"],10)
        self.assertEqual(result["correlated_exact_count"],0)
        self.assertFalse(result["passed"])
        run=json.loads((STOCK/"run.json").read_bytes())
        self.assertEqual(result["console_sha256"],run["console_sha256"])


if __name__=="__main__":
    unittest.main()

