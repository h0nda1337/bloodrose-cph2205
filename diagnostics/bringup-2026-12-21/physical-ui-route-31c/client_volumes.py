"""Load the original UI volume checker privately, with one additional pinned graphics role."""
from pathlib import Path
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BRIDGE=ROOT/'window-route-abi-01'
PARENT=ROOT/'physical-ui-capacity-01/ui_volumes.py'
def module(path,digest):
    if path.resolve(strict=True)!=path or path.stat().st_nlink!=1 or sha256(path.read_bytes()).hexdigest()!=digest:
        raise ValueError('Changed '+path.name)
    spec=spec_from_file_location('route_'+path.stem,path)
    mod=module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
ui=module(PARENT,'42102eb8de6195ef3e855d8ba1eb1af074fdbda82ce116f28b9228956b1de20f')
route=module(BRIDGE/'route_volume.py','985bfefb5778fa3b328113a9a932c2ac6deef54a6e86eda96ab78b03d73e8e8d')
adapter=module(BRIDGE/'client_route.py','721f0f1640b8c8468dd9d0e66ff82bc52a67e500ad8244d42403c2b18842c488')
original_roles=ui._roles

def roles(graphics_path, graphics_sha):
    old=original_roles(graphics_path,graphics_sha)
    result=route.select(old)
    ui._check(result[:4]==old[:4] and result[4].sha==route.NEW and result[4].size%4096==0 and
              ui._member(result[4].path).stat().st_size==result[4].size and
              sum(v.size for v in result)<=ui.LIMIT and len({v.path for v in result})==5 and
              len({v.sha for v in result})==5,'Unexpected client bindings')
    return result

ui._roles=roles
