"""Local physical-ABI graphics image. This program has no device or installer path."""
from pathlib import Path
from unittest.mock import patch
import json,sys
from check_fill import ROOT,HERE,pin,need
pin(HERE/'fill_overlay.py','73ae520dd3ca4cbff78b6c28110cc3f30fcc9c0dd1c74ba82ff01adf9e363e27')
import fill_overlay as base
PROFILE=('ui-setup-sim-03/physical','5bfe64948018a0b6b7a61f1aa808ee324d34551ba7f3be4235eeee00a6afd223',
         'f7b20d0b8b5676c0c483a6c06c2c8e940b2420812c13714bee420cbc3eff834d','8e105799-47d1-498d-99b2-16221eadf852')
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--verify']),'Expected --verify or no arguments')
    data=json.loads(pin(HERE/'physical-binary/build.json',PROFILE[2]))
    need(not data['physical'] and not data['vm_only'] and data['tests_sha256']=='81f03dcc437f4c830162c89ad4ec4038f440e39e8d80567cb77ca02f630d6b4b' and
         data['trial_binary_sha256']=='7a45d7b1b2724d9bb2d7edcc5e8784d26c9e1fd91867b8701417cdfe5cfc18da' and
         data['parent_sha256']=='80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd','Physical trial binary')
    with patch.dict(base.PROFILE,{'physical':PROFILE},clear=True):
        base.create('physical',len(sys.argv)>1)
