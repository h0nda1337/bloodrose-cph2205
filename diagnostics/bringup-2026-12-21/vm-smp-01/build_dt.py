"""Derive static CPU topology only, using fdtput. No monitor or emulator is started."""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
from subprocess import check_output
from tempfile import TemporaryDirectory
import libfdt

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
RAM=ROOT/"recovery-volume-bundle-01/handoff/ram14"
FRAME=RAM/"framework-advance-01"
P=FRAME/"candidate-39-ram-audio"
Q=FRAME/"candidate-40-ram-ui"
PANEL=ROOT/"simpledrm-vm-panel-01/probe-03/board.dtb"
PANEL_SHA="c6aa933502998c3c9546454c4e3dc9ae74c8b78f28c2bcc3c080865894c1c574"
BASE="56e6358fc8b4b28e1a1f4e6f5ca45ca360ebe1e2b87cfbec87ad65171e801b9a"
SEAL="dc28b12e0de7f05bfbdff070c5fe8793b29bb5845841f649fb7344ffcd18868e"
NAME="runtime-panel-4cpu.dtb"
MAP="/cpus/cpu-map/socket0/cluster0"
HANDLES=(0x8002,0x8001,0x8006,0x8007,0x8008,0x8009)
FDT=Path("/usr/bin/fdtput")
TOOL_SHA="cab170248595798c4d20fafcb8ed6b36175172f5c94100d3c3212a73c8b90507"
sha=lambda b:sha256(b).hexdigest()
cell=lambda *words:pack(">"+"I"*len(words),*words)


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def pinned(path,expected):
    require(path.resolve(strict=True)==path and path.is_file() and not path.is_symlink(), "Path mismatch "+path.name)
    data=path.read_bytes()
    require(sha(data)==expected, "Unexpected SHA256 "+path.name)
    return data


def tree(blob):
    dt=libfdt.Fdt(blob)
    require(dt.totalsize()==len(blob),"Trailing bytes")
    state={}
    end=-libfdt.NOTFOUND
    def children(node,path):
        props={}
        n=dt.first_property_offset(node,quiet=(libfdt.NOTFOUND,))
        while n!=end:
            p=dt.get_property_by_offset(n)
            require(p.name not in props,"Duplicate property")
            props[p.name]=bytes(p)
            n=dt.next_property_offset(n,quiet=(libfdt.NOTFOUND,))
        require(path not in state,"Duplicate node")
        state[path]=props
        child=dt.first_subnode(node,quiet=(libfdt.NOTFOUND,))
        while child!=end:
            children(child,path.rstrip("/")+"/"+dt.get_name(child))
            child=dt.next_subnode(child,quiet=(libfdt.NOTFOUND,))
    children(0,"/")
    attrs=(dt.version(),dt.last_comp_version(),dt.boot_cpuid_phys(),
           [dt.get_mem_rsv(i) for i in range(dt.num_mem_rsv())])
    return state,attrs


def reference():
    src=pinned(P/"runtime-panel.dtb",BASE)
    require(src==pinned(Q/"runtime-panel.dtb",BASE),"Repeat DT mismatch")
    pinned(PANEL,PANEL_SHA)
    for path in (P,Q):
        receipt=json.loads(pinned(path/"audio-check.json",SEAL))
        prep=json.loads(pinned(path/"prepared.json",receipt["files"]["prepared.json"]))
        require(prep["dt"]["sha256"]==BASE and prep["dt"]["base_sha256"]==PANEL_SHA,"Unsealed board")
    return src


def verify_board(state,n):
    require(n in (2,4,6),"Unsupported topology")
    require(state["/cpus"]=={"#size-cells":cell(0),"#address-cells":cell(1)},"CPU bus")
    handles=[p["phandle"] for p in state.values() if "phandle" in p]
    require(len(handles)==len(set(handles)) and all(len(x)==4 and x not in (cell(0),cell(0xffffffff))
            for x in handles),"Phandle collision")
    require([x for x in state if x.startswith("/cpus/cpu@")]==[f"/cpus/cpu@{i}" for i in range(n)],
            "CPU node order")
    require([x for x in state if x.startswith(MAP+"/core")]==[f"{MAP}/core{i}" for i in range(n)],
            "CPU map order")
    for i in range(n):
        cpu=state[f"/cpus/cpu@{i}"]
        require(cpu=={"phandle":cell(HANDLES[i]),"reg":cell(i),"enable-method":b"psci\0",
                      "compatible":b"arm,cortex-a55\0","device_type":b"cpu\0"},"CPU attributes")
        require(state[f"{MAP}/core{i}"]=={"cpu":cell(HANDLES[i])},"CPU map reference")
    require(state["/psci"]["method"]==b"hvc\0" and state["/psci"]["cpu_on"]==cell(0xc4000003),"PSCI")
    require(state["/intc@8000000"]["compatible"]==b"arm,gic-v3\0" and
            state["/intc@8000000"]["reg"]==cell(0,0x8000000,0,0x10000,0,0x80a0000,0,0xf60000) and
            n*0x20000 <= 0xf60000,"GICv3 redistributor range")
    require(state["/memory@40000000"]["reg"]==cell(0,0x40000000,4,0),"RAM")
    region=cell(1,0x80000000,0,0x9f6000)
    require(state["/reserved-memory/panel@180000000"]=={"reg":region,"no-map":b""},"No-map reservation")
    require(state["/chosen/framebuffer@180000000"]=={"reg":region,"format":b"a8r8g8b8\0",
            "stride":cell(4352),"height":cell(2400),"width":cell(1080),
            "compatible":b"simple-framebuffer\0"},"Framebuffer")


def verify_delta(src,out,n):
    before,attrs=tree(src)
    after,attrs2=tree(out)
    require(attrs==attrs2,"Boot CPU, version or reservation table changed")
    verify_board(before,2)
    verify_board(after,n)
    added={v for i in range(2,n) for v in (f"/cpus/cpu@{i}",f"{MAP}/core{i}")}
    require(set(after)==set(before)|added and [k for k in after if k not in added]==list(before),
            "Unexpected node or original ordering changed")
    for k in before:
        require(list(before[k].items())==list(after[k].items()),"Existing property or ordering changed at "+k)
    return {k:{key:value.hex() for key,value in after[k].items()} for k in sorted(added)}


def cpu_padding(blob,i):
    dt=libfdt.Fdt(blob)
    node=dt.path_offset(f"/cpus/cpu@{i}")
    offset=dt.first_property_offset(node)
    while offset!=-libfdt.NOTFOUND:
        prop=dt.get_property_by_offset(offset)
        if len(prop)%4:
            pos=dt.off_dt_struct()+offset+12+len(prop)
            yield prop.name,slice(pos,pos+(-len(prop))%4)
        offset=dt.next_property_offset(offset,quiet=(libfdt.NOTFOUND,))


def preserve_padding(src,modified,n):
    # fdtput reuses buffer padding when inserting 5- and 15-byte strings.
    # Restore the old unused bytes, zero only the new alignment padding.
    data=bytearray(modified)
    for i in range(n):
        old=dict(cpu_padding(src,i)) if i<2 else {}
        for name,area in cpu_padding(modified,i):
            data[area]=src[old[name]] if i<2 else bytes(area.stop-area.start)
    require(tree(modified)==tree(data),"Alignment changes affected DT contents")
    return bytes(data)


def derive(n=4):
    require(n in (4,6), "Only the reviewed CPU counts")
    pinned(FDT,TOOL_SHA)
    src=reference()
    state,_=tree(src)
    verify_board(state,2)
    with TemporaryDirectory(dir=HERE) as temp:
        temp=Path(temp)
        dt=temp/"board.dtb"
        dt.write_bytes(src)
        def put(flag,*args):
            check_output([str(FDT),*flag,str(dt),*args],cwd=temp)
        def make(path,props):
            put(["-c"],path)
            for key,data in reversed(list(props.items())):
                put(["-t","bx"],path,key,*(f"{b:02x}" for b in data))
        # libfdt prepends children. Reconstruct this one bus in reverse to keep
        # CPU0 and CPU1 first, with the original ordering and exact phandles.
        put(["-r"],"/cpus/cpu-map","/cpus/cpu@0","/cpus/cpu@1")
        for i in reversed(range(n)):
            props=state["/cpus/cpu@0"] | {"phandle":cell(HANDLES[i]),"reg":cell(i)}
            make(f"/cpus/cpu@{i}",props)
        for path in ("/cpus/cpu-map","/cpus/cpu-map/socket0",MAP):
            make(path,{})
        for i in reversed(range(n)):
            make(f"{MAP}/core{i}",{"cpu":cell(HANDLES[i])})
        out=preserve_padding(src,dt.read_bytes(),n)
        dt.write_bytes(out)
        added=verify_delta(src,out,n)
        put(["-r"],*sorted(added))
        require(dt.read_bytes()==src,"Removing added nodes did not recover the original DTB byte-for-byte")
    return out,{"source_sha256":BASE,"sha256":sha(out),"vcpus":n,"bytes":len(out),
                "fdtput_sha256":TOOL_SHA,"added_nodes_hex":added,
                "changed_original_properties":0,"source_identical_after_removing_new_nodes":True,
                "qemu_executed":False,"linux_online_verified":False}


def save(path,data):
    if path.exists():
        require(path.read_bytes()==data,"Refusing to overwrite "+path.name)
    else:
        with path.open("xb") as f:
            f.write(data)


if __name__=="__main__":
    output,details=derive(4)
    save(HERE/NAME,output)
    save(HERE/"dt-check.json",(json.dumps(details,indent=2)+"\n").encode())
    print(NAME,details["sha256"],details["bytes"])
