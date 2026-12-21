"""Offline regression checks. No equipment, USB, activation or reusable image."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import json
import subprocess
import sys
import trial30 as t

def fixture(*args):
    props = {"ro.product.model":"CPH2205", "ro.product.manufacturer":"OPPO",
             "sys.boot_completed":"1", "ro.bootmode":"normal", "ro.build.version.release":"13",
             "ro.build.version.ota":t.target.OTA}
    if args == ("get-serialno",):
        return t.SERIAL
    if args == ("shell", "uname", "-r"):
        return "4.19.191+"
    if args == ("shell", "dumpsys", "battery"):
        return "level: 47\nscale: 100\n"
    if args[:2] == ("shell", "getprop"):
        return props[args[2]]
    raise AssertionError("Unexpected ADB command")


class Offline(unittest.TestCase):
    def setUp(self):
        launch = subprocess.Popen
        def only_avb(args, **kwargs):
            self.assertEqual(args[:2], [sys.executable, str(t.pack.AVBTOOL)])
            self.assertIn(args[2], ("add_hash_footer", "verify_image"))
            self.assertEqual(args[3], "--image")
            self.assertTrue(Path(args[4]).resolve().is_relative_to(self.run_dir))
            return launch(args, **kwargs)
        self.guard = patch.object(subprocess, "Popen", side_effect=only_avb)
        self.guard.start()
        self.addCleanup(self.guard.stop)
        folder = TemporaryDirectory(dir=t.HERE, prefix=".discard-")
        self.addCleanup(folder.cleanup)
        self.run_dir = Path(folder.name)

    def test_expired(self):
        for delta in (-121, 10):
            sub = self.run_dir / str(delta)
            t.runner.preflight(sub, reader=fixture, utc=datetime.now(timezone.utc)+timedelta(seconds=delta))
            with self.assertRaisesRegex(ValueError, "expired"):
                t.recent(sub / "preflight.json")

    def test_reject_other_target(self):
        for key, value in [("get-serialno","wrong"), ("ro.product.model","motorola"), ("ro.bootmode","recovery"),
                           ("ro.build.version.ota","wrong"), ("battery","level: 9\nscale: 100\n")]:
            with self.assertRaises(ValueError):
                t.runner.preflight(self.run_dir, reader=lambda *args: value if args[-1] == key else fixture(*args))
            self.assertFalse((self.run_dir/"preflight.json").exists())

    def test_dt_constraints(self):
        pack=t.pack
        kit=t.kit
        body=pack.AndroidV2(kit.read(pack.PARENT,pack.PARENT_SHA,pack.PARTITION_SIZE))
        prev=body.components['recovery_dtbo']
        current=kit.table(prev)
        self.assertNotEqual(current,prev)
        self.assertEqual(kit.records(current)[1][:9],kit.records(prev)[1][:9])
        for corrupt in (current,prev[:-1],prev[:-1]+bytes([prev[-1]^1])):
            self.assertRaises(ValueError,kit.table,corrupt)
        self.assertFalse(kit.dt_receipt(dict(dt_preserved=True)))
        self.assertRaises(ValueError,kit.launcher,25,kit.COMPILE30,kit.MANIFEST30)
        self.assertRaises(ValueError,kit.launcher,30,kit.COMPILE30,'0'*64)

    def test_live_format(self):
        reviewed = t.review()
        t.runner.preflight(self.run_dir, reader=fixture)
        summary = t.package(self.run_dir, reviewed)
        receiver = t.dependencies()
        self.assertEqual(receiver.validate30(self.run_dir), summary)
        pkg = self.run_dir / "package"
        raw = t.kit.read(pkg/"recovery.img", summary["candidate_sha256"], t.pack.PARTITION_SIZE)
        build = json.loads(t.kit.read(pkg/"build.json", summary["build_sha256"]))
        observation = t.recent(self.run_dir/"preflight.json")
        self.assertEqual(summary["arm"], "ui-30")
        with self.assertRaises(ValueError):
            t.verify_image(raw, build, *reviewed[1:], dict(observation, battery_percent=49))
        with self.assertRaises(ValueError):
            t.verify_image(raw, dict(build,kernel_build=22), *reviewed[1:], observation)
        with self.assertRaises(ValueError):
            t.verify_image(raw[:-1], build, *reviewed[1:], observation)
        with self.assertRaises(ValueError):
            t.package(self.run_dir, reviewed)
        # Exercise the real review and installer with fake USB reads. No process
        # below can run outside the AVB-only allowlist in setUp.
        def query(*args):
            if args == ("devices","-l"):
                return t.SERIAL+"       fastboot\n"
            self.assertEqual(args[:3], ("-s",t.SERIAL,"getvar"))
            prop = args[3]
            values = {"product":"k79v1_64","unlocked":"yes","is-userspace":"no",
                      "partition-size:recovery":"0x4000000","max-download-size":"0x8000000"}
            return prop+": "+values[prop]+"\n"

        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()), \
             patch.object(t, "adb_state", return_value=None), patch.object(t.installer,"query", side_effect=query), \
             patch.object(t.subprocess,"run") as flash:
            with patch.object(t.installer, "getvar", return_value="wrong"), self.assertRaises(SystemExit):
                t.apply_once(self.run_dir, summary)
            self.assertFalse((pkg / "fastboot-preinstall.json").exists())
            flash.assert_not_called()
            with patch.object(t.installer, "query", return_value=query("devices","-l")+"extra fastboot\n"), \
                 self.assertRaises(ValueError):
                t.apply_once(self.run_dir, summary)
            flash.assert_not_called()
            flash.return_value = t.SimpleNamespace(returncode=0, stdout="Writing 'recovery' OKAY\n")
            t.apply_once(self.run_dir, summary)
            self.assertEqual(flash.call_count, 1)
            self.assertEqual(flash.call_args.args[0],
                             [t.installer.FASTBOOT,"-s",t.SERIAL,"flash","recovery",str(pkg/"recovery.img")])
            with self.assertRaises(SystemExit):
                t.apply_once(self.run_dir, summary)
            self.assertEqual(flash.call_count, 1)

    def test_usb(self):
        empty = "List of devices attached\n\n"
        listed = empty + t.SERIAL + "\tdevice product:test model:CPH2205\n"
        self.assertEqual(t.rows(listed, True), "device")
        self.assertIsNone(t.rows(empty, True))
        self.assertIsNone(t.rows(""))
        with self.assertRaises(ValueError):
            t.rows("unknown fastboot")
        with self.assertRaises(ValueError):
            t.rows(listed+"unknown device\n", True)
        with self.assertRaises(ValueError):
            t.rows(listed+t.SERIAL+" device\n", True)
        for state in (None,"unauthorized","offline","recovery"):
            with patch.object(t, "adb_state", return_value=state), self.assertRaises(ValueError):
                t.only_coloros()

    def test_ui_observation_on_return(self):
        with patch.object(t,"adb_state", return_value="device"), patch.object(t.target, "read", side_effect=fixture), \
             patch.object(t.installer, "query", return_value=""), patch.object(t.runner, "preflight",
                 side_effect=lambda root: dict(model="CPH2205", battery_percent=47)):
            with patch("builtins.print"):
                t.confirm_return(self.run_dir, 5)
        self.assertEqual(json.loads((self.run_dir/"post-coloros.json").read_bytes())["properties"]["ro.product.model"],
                         "CPH2205")


