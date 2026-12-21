"""Generate one fixed profile binding for either RAM launcher. Does not mount anything on the host."""
from pathlib import Path
from hashlib import sha256
import ast
from xml.etree import ElementTree as XML

HERE=Path(__file__).resolve().parent
CONTROL='2e8d983049ff78c3c0359ab23692cb8ef585805ac14f3b90d78a61c56a4e86aa'
BIND='f6f2fb9f99b0daf4976725b880482fda7003afa1b9c56a24a9cbd0e01f226f1f'
TARGET=b'static int runtime_prepare_root(struct android_ram_context *context)'
HOOK=b'br_bind_running_init(root, &context->self) ||'
ACTIVATE=b'bootstrap_install_assets() ||'
READY=b'    runtime_log("motorola-init-second-stage-exec", 0);'
CHECK=b'    if (br_ram_radio_check()) return 109;\n    runtime_log("radio-profile-ready", 0);\n'

def require(ok):
    if not ok:
        raise ValueError('Unexpected radio configuration or launcher')

def once(raw,old,new):
    require(raw.count(old)==1)
    return raw.replace(old,new)

def read(name,expected):
    path=HERE/name
    require(path.resolve()==path and path.is_file() and path.stat().st_nlink==1)
    raw=path.read_bytes()
    require(sha256(raw).hexdigest()==expected)
    return raw

def config():
    original=read('ram_radio.h',CONTROL)
    raw=original.split(b'static const char br_radio_config[] =\n')[1].split(b';\n',1)[0]
    xml=b''.join(ast.literal_eval(l.strip().decode('ascii')).encode('ascii') for l in raw.splitlines())
    root=XML.fromstring(xml)
    require([x.tag for x in root.iter()]==['config','scan-in-config','disallowed-scan-path'] and
            root[0].attrib=={'config':'ro.boot.init_rc','value':'/bloodrose/init.rc'} and
            root[0][0].attrib=={'name':'/system_ext/priv-app/radio_interactor_service'})
    return xml

def helper():
    raw=read('ram_radio.h',CONTROL)
    base=raw[:raw.index(b'    if (mkdir(br_radio_dir,')]
    base=base[:base.index(b'    const unsigned long mode =')]+base[base.index(b'    struct stat node;'):]
    check=raw[raw.index(b'static int br_ram_radio_check(void)'):]
    result=base+b'    return br_radio_erofs();\n}\n\n'+check
    anchor=b'static int br_ram_radio_profile(void)'
    new=once(result,anchor,read('bind_radio.h',BIND)+b'\n'+anchor)
    require(b'setxattr(' not in new and b'O_WRONLY' not in new and b'br_ram_radio_profile' in new
            and len(config())>0 and new.count(b'br_bind_radio(')==1)
    return new

def install(src):
    require(b'br_ram_radio_profile' not in src)
    src=once(src,TARGET,helper()+b'\n'+TARGET)
    src=once(src,HOOK,b'br_bind_radio(context->batch, root) ||\n        '+HOOK)
    src=once(src,ACTIVATE,ACTIVATE+b'\n        br_ram_radio_profile() ||')
    return once(src,READY,CHECK+READY)

