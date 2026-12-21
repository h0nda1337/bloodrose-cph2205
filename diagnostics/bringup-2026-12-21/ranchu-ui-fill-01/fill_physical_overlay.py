"""Local physical-ABI graphics image. This program has no device or installer path."""
from pathlib import Path
from unittest.mock import patch
import json,sys
from check_fill import ROOT,HERE,pin,need
pin(HERE/'fill_overlay.py','146a68ca433d414489e42f0ae360d7648704b960c788c72a4bab79eeabfd5e20')
import fill_overlay as base
PROFILE=('ui-setup-contrast-02/physical','813602ca519b9c6a339b11ef43b028f629002f60e114280a0b9b63092fdf1ff7',
         'b139f8b3e328c78522295508f55a17c2c39dd9b485f4e694a328850a84d71e77','72a9ae53-6dd1-48d8-b731-bc949a501b5e')
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--verify']),'Expected --verify or no arguments')
    data=json.loads(pin(HERE/'physical-binary/build.json',PROFILE[2]))
    need(not data['physical'] and not data['vm_only'] and data['tests_sha256']=='504cab68eb160633cd1c92426cbf94ac65c2582c1cd334f334b582ce84cca2ee' and
         data['trial_binary_sha256']=='2ae72131bfad9c4900cb16f480a82e7e8d3865a0a04b472d01afdebe5a0c7ad9' and
         data['parent_sha256']=='80dc399e427aca67c313b73d142a809938af345f0527e7a4c6653b192ab7c8cd','Physical trial binary')
    with patch.dict(base.PROFILE,{'physical':PROFILE},clear=True):
        base.create('physical',len(sys.argv)>1)
