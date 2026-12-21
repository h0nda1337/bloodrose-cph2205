"""Independent #33 evidence for the BloodRoseCPU producer in a diskless Android VM.

The caller seals the binary at /system/bin/bootanimation in its bundle. This
module links the selected executable, one kernel exec, the Android service
and real ALOGI records to ordered QMP scanouts. It never alters the console.
"""
from bisect import bisect_right
from hashlib import sha256
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
PANEL = str(ROOT/"simpledrm-vm-panel-01")
if PANEL not in sys.path:
    sys.path.insert(0,PANEL)
from verify_panel_cover import cover_references, verify_cover

MINIMUM = 10
ORDER = (*range(61),100,101,*range(61,100))
KERNEL = re.compile(r"^\[\s*\d+\.\d+\]\[\s*T(\d+)\]\s+(.+)$")
KERNEL_SUFFIX = re.compile(r"\[\s*\d+\.\d+\]\[\s*T\d+\]")
EXEC = re.compile(r"sched_process_exec: filename=/system/bin/(surfaceflinger|bootanimation) pid=(\d+) old_pid=(\d+)\b")
INIT = re.compile(r"init: \.\.\. started service 'bootanim' has pid (\d+)\b")
PLAYER = re.compile(r"^(\d\d-\d\d\s+\d\d:\d\d:\d\d\.\d+)\s+([1-9]\d*)\s+([1-9]\d*)\s+I\s+BloodRoseCPU\s*:\s*BRPLAYER/1 (.*)$")
TIMING = re.compile(r"n=(\d{1,20}) id=(\d{1,3}) ns=(\d{1,20}),(\d{1,20}),(\d{1,20}),(\d{1,20}),(\d{1,20})")
FILENAME = re.compile(r"part([01])/poweron_(\d{2,3})\.png")
BOUND = None


def _binary(path,pin):
    data=path.read_bytes()
    if (not re.fullmatch(r"[a-f0-9]{64}",pin) or sha256(data).hexdigest()!=pin or
            len(data)<64 or data[:6]!=b"\x7fELF\x02\x01" or data[16:20]!=b"\x03\x00\xb7\x00" or
            any(s not in data for s in (b"BloodRoseCPU",b"BRPLAYER/1 stage=start",b"BRPLAYER/1 n="))):
        raise ValueError("Expected the pinned Android ARM64 PIE of the #33 BloodRoseCPU producer")
    return dict(guest_path="/system/bin/bootanimation",elf_sha256=pin,elf_bytes=len(data),
                source="Caller-verified bundle entry and matching local ELF. No runtime ELF readback.")


def bind_producer(elf_path,expected_sha256):
    """Call once after verifying the actual bundle member, before the VM starts."""
    global BOUND
    BOUND=None
    path=Path(elf_path).resolve(strict=True)
    result=_binary(path,expected_sha256)
    BOUND=(path,expected_sha256)
    return result


def numeric_id(n):
    return ORDER[n if n<61 else 61+(n-61)%41]


def nested_runtime(transcript):
    """Runner-compatible parser. Android PIDs are distinct from kernel TIDs."""
    starts,execs,sf,updates,conflicts=[],[],[],[],[]
    markers,posts,exits,windows,seen={}, {}, {},[],set()
    malformed=0
    actors=set()
    for i,row in enumerate(transcript.splitlines(),1):
        if k:=KERNEL.match(row):
            task,body=k.groups()
            if m:=EXEC.match(body):
                name,pid,old=m.groups()
                if old!=pid or pid!=task:
                    conflicts.append(i)
                (sf if name=="surfaceflinger" else execs).append((i,pid))
            elif m:=INIT.match(body):
                starts.append((i,m[1]))
            elif body.startswith("br_simpledrm_update: "):
                updates.append(i)
            elif re.match(r"init: Service 'bootanim' .*(?:received signal|exited with status [1-9])",body):
                conflicts.append(i)
            continue
        text=KERNEL_SUFFIX.split(row,1)[0].rstrip()
        entry=PLAYER.fullmatch(text)
        if not entry or text in seen:
            continue
        seen.add(text)
        stamp,pid,tid,message=entry.groups()
        actors.add(pid)
        if message=="stage=start":
            markers[(pid,tid,stamp)]=i
        elif m:=re.fullmatch(r"stage=window w=(\d+) h=(\d+) fmt=(\d+)",message):
            width,height,fmt=map(int,m.groups())
            windows.append(dict(line=i,width=width,height=height,format=fmt))
            if (width,height)!=(1080,2400) or fmt not in (1,2):
                conflicts.append(i)
        elif message.startswith("stage=exit "):
            exits[i]=message
            if message!="stage=exit result=0":
                conflicts.append(i)
        elif m:=TIMING.fullmatch(message):
            n,fid,decode,ready,due,begin,end=map(int,m.groups())
            timing=(decode,ready,due,begin,end)
            if not (0<=n<128 and fid==numeric_id(n) and 0<decode<=ready<=begin<=end<(1<<64)
                    and due<=begin and (n or due==0)):
                conflicts.append(i)
                continue
            if n in posts:
                if posts[n]["ns"]!=timing:
                    conflicts.append(i)
                continue
            posts[n]=dict(n=n,id=fid,ns=timing,pid=pid,tid=tid,line=i)
        elif message.startswith("n="):
            # Serial lines can be split by a kernel event. No reconstruction or invented samples.
            malformed+=1
    rows=sorted(posts.values(),key=lambda x:x["n"])
    for prior,current in zip(rows,rows[1:]):
        if prior["ns"][4]>current["ns"][3]:
            conflicts.append(current["line"])
    unique=len(execs)==len(starts)==len(markers)==1
    matching=bool(unique and actors=={starts[0][1]} and sf and rows and
                  min(pos for pos,_ in sf)<execs[0][0] and
                  max(starts[0][0],execs[0][0])<next(iter(markers.values()))<min(r["line"] for r in rows))
    after=[i for i in updates if execs and i>execs[0][0]]
    return dict(kernel_bootanim_exec_pids=[pid for _,pid in execs],
                android_init_bootanim_service_pids=[pid for _,pid in starts],
                kernel_surfaceflinger_exec_pids=[pid for _,pid in sf],android_brplayer_pids=sorted(actors),
                start_lines=list(markers.values()),windows=windows,exit_records=exits,invalid_lines=conflicts,
                incomplete_post_lines=malformed,post_count=len(rows),events=rows,
                simpledrm_updates_after_exec=len(after),one_service_and_producer=matching,
                passed=bool(matching and not conflicts and after and len(rows)>=MINIMUM))


def _frame_map():
    refs={}
    for digest,items in cover_references().items():
        if len(items)!=1:
            raise ValueError("Expected unique full-screen RGB hashes")
        parsed=FILENAME.fullmatch(items[0][0])
        if not parsed:
            raise ValueError("Unexpected frame name")
        part,fid=map(int,parsed.groups())
        if part!=int(fid>=61):
            raise ValueError("Unexpected movie partition")
        refs[digest]=fid
    if len(refs)!=102 or set(refs.values())!=set(range(102)):
        raise ValueError("Unexpected movie fingerprint inventory")
    return refs


def correlate(runtime,digests,refs):
    """Count unique exact RGB captures with a matching, later ordinal in the real trace."""
    ordinals={}
    for row in runtime["events"]:
        ordinals.setdefault(row["id"],[]).append(row["n"])
    hits=[]
    seen=set()
    previous=-1
    for digest in digests:
        if digest in seen or digest not in refs:
            continue
        fid=refs[digest]
        choices=ordinals.get(fid,[])
        index=bisect_right(choices,previous)
        if index==len(choices):
            continue
        previous=choices[index]
        hits.append(dict(n=previous,id=fid,rgb_sha256=digest))
        seen.add(digest)
    return hits


def capture_ready(transcript,exact):
    """Early exit condition. The final verifier additionally enforces capture order."""
    if len(exact)<MINIMUM:
        return False
    runtime=nested_runtime(transcript)
    if not runtime["passed"]:
        return False
    refs=_frame_map()
    ids={refs[rgb] for rgb in exact if rgb in refs}
    return len(ids & {r["id"] for r in runtime["events"]})>=MINIMUM


def verify_rgb(frames,console,bloodrose_color=False,panel_cover=False):
    if not (panel_cover and bloodrose_color):
        raise ValueError("Use only for the 1080x2400 BloodRose cover profile")
    if BOUND is None:
        raise ValueError("Bind the verified producer ELF before starting the runner")
    binary=_binary(*BOUND)
    path=Path(console)
    transcript=path.read_bytes()
    runtime=nested_runtime(transcript.decode(errors="replace"))
    captures=[Path(frame) for frame in frames]
    panel=verify_cover(captures,path)
    if path.read_bytes()!=transcript:
        raise ValueError("Use a complete immutable guest console")
    digests=[row["rgb_sha256"] for row in panel["captures"] if row["exact_panel_match"]]
    links=correlate(runtime,digests,_frame_map())
    # Leave the stock log evidence untouched. It cannot certify a different producer.
    return dict(panel,stock_verifier_passed=panel["passed"],
                evidence_type="BloodRoseCPU/BRPLAYER/1 QEMU, no stock Android log emulation",
                cpu_producer=binary,nested_pid_namespace_runtime=runtime,correlated_exact_frames=links,
                correlated_exact_count=len(links),console_sha256=sha256(transcript).hexdigest(),
                passed=bool(runtime["passed"] and panel["simpledrm_update_traced"] and panel["forward_motion_observed"]
                            and panel["exact_distinct_movie_frames"]>=MINIMUM and len(links)>=MINIMUM))

