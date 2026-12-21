"""Align the isolated guest's two ISurfaceComposer proxies to its exact Android 14 server.

No changes to the AIDL server, its access checks, method bodies or parcel format.
This module has no device transport. Operate only on sealed local inputs and copies.
"""
from pathlib import Path
import hashlib, re, struct, subprocess

ROOT = Path(__file__).resolve().parent.parent
SYSTEM = ROOT / 'erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img'
SYSTEM_SHA = '728e0adc6a2b10c5ab9e3d15a7c1882da4349503cecfa13fe4b2bd5109d45113'
SERVER = 'ac7a9a89cad7c765f45d79ed825efa3de289478b8ae2ff0fb4516ec763df07d7'
WRITER = 'a97768dbe5e14c88ad3988a1325e47194212fb257199e6cab88c42c92d006c52'
CLIENT = {64: '28a7273c56ee603c49cece46d1d6bb14b7d67eb05864e3c832b5cccd68bc34db',
          32: '906bde576cee100cd5e86802a54282de6da055f954210f034cad22f0cb421b71'}
NAMES = ('setUniDesiredDisplayModeSpecs getDisplayBrightnessSupport setDisplayBrightness '
         'addHdrLayerInfoListener removeHdrLayerInfoListener notifyPowerBoost setGlobalShadowSettings '
         'getDisplayDecorationSupport setOverrideFrameRate getGpuContextPriority getMaxAcquiredBufferCount '
         'addWindowInfosListener removeWindowInfosListener getOverlaySupport').split()
# Original Motorola virtual addresses, not file offsets. Both clients have the vendor insertion at 48.
ADDRESS = {
 64: (0x12d9f4, 0x12dc10, 0x12de44, 0x12e074, 0x12e2a4, 0x12e450, 0x12e69c,
      0x12e900, 0x12eb34, 0x12ed30, 0x12ef30, 0x12f150, 0x12f364, 0x12f550),
 32: (0xd0f5c, 0xd10d0, 0xd1258, 0xd13d8, 0xd1558, 0xd167c, 0xd1816,
      0xd19cc, 0xd1b54, 0xd1cb6, 0xd1e22, 0xd1fa0, 0xd2116, 0xd2276)
}
CLIENT_FILES = {64:'system/lib64/libgui.so', 32:'system/lib/libgui.so'}
COPIES = {64:'client64.so', 32:'client32.so'}

def need(cond, msg):
    if not cond:
        raise ValueError(msg)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def mapped(code):
    # The vendor-only method has no counterpart. Keep it outside [1,60], on the
    # verified server's unimplemented transaction path. Never alias it to a real method.
    need(1 <= code <= 61, 'Unknown proxy method')
    return 61 if code == 48 else code - int(code > 48)

def server_check(sf, writer, lib64):
    from proxy_ids import inspect_proxy
    data = sf.read_bytes()
    need(sha(data) == SERVER and sha(writer.read_bytes()) == WRITER and sha(lib64.read_bytes()) == CLIENT[64],
         'Server or proxy not from this profile')
    client = inspect_proxy(lib64)
    c, s = [{i:r[0] for i,r in inspect_proxy(lib).items()} for lib in (writer, sf)]
    need(s == c and set(s) == set(range(1,61)) and set(client) == set(range(1,62)), 'AIDL coverage')
    need([client[i][0] for i in range(48,62)] == NAMES and
         [client[i][1] for i in range(48,62)] == list(map(hex, ADDRESS[64])), 'Client drift')
    need(len(set(s.values())) == 60 and {mapped(i) for i in client} == set(client), 'Collision')
    for code, (name, _) in client.items():
        need(s.get(mapped(code)) == (None if code == 48 else name), 'Wrong transaction for ' + name)
    # Match the switch labels in the pinned server to the AIDL trace names, not just the proxy.
    for code, marker in ((58,0x42feb), (59,0x4eff5), (60,0x49410)):
        entry = 0x2b47fc + 4 * struct.unpack_from('<H',data,0x6cba4 + (code-1)*2)[0]
        need(data[marker:].startswith(('AIDL::cpp::ISurfaceComposer::'+s[code]+'::cppServer\0').encode()),'Trace')
        pairs = []
        for pc in range(entry, entry + 80, 4):
            adrp, add = struct.unpack_from('<II',data,pc)
            if adrp & 0x9f00001f == 0x90000001 and add & 0xffc003ff == 0x91000021:
                page = ((adrp >> 5 & 0x7ffff) << 2) | (adrp >> 29 & 3)
                if page & 0x100000:
                    page -= 0x200000
                pairs.append((pc & ~4095) + (page<<12) + (add>>10 & 4095))
        need(marker in pairs,'Mismatched server dispatch')
    return {str(i):s[i] for i in range(1,61)}

def verify_method_ranges(path, bits):
    txt = subprocess.check_output(['llvm-nm-19','-DC','-S','--defined-only',path], text=True)
    methods = {}
    for ln in txt.splitlines():
        m = re.match(r'^(\w+)\s+(\w+)\s+T android::gui::BpSurfaceComposer::(\w+)\(',ln)
        if m and m[3] != 'BpSurfaceComposer':
            need(m[3] not in methods, 'Unexpected overload')
            methods[m[3]] = (int(m[1],16),int(m[2],16))
    need(len(methods) == 61, 'Unexpected interface')
    for name, addr in zip(NAMES,ADDRESS[bits],strict=True):
        start, size = methods[name]
        need(start <= addr < start+size, 'Method bounds')

def instruction(bits, code):
    if bits == 64:
        return struct.pack('<I',0x52800001 | code<<5) # mov w1,#id
    need(bits == 32, 'Wrong architecture')
    return struct.pack('<H',0x2100 | code) # movs r1,#id (Thumb)

def adapt(original, bits):
    need(sha(original)==CLIENT[bits], 'Client identity')
    out = bytearray(original)
    changes = []
    for code, (addr, name) in enumerate(zip(ADDRESS[bits],NAMES,strict=True),48):
        offset = addr - (0 if bits == 64 else 0x10000)
        old = instruction(bits,code)
        new = instruction(bits,mapped(code))
        need(out[offset:offset+len(old)] == old, 'Operand changed in ' + name)
        if bits == 32:
            need(any(struct.unpack_from('<H',out,pos)[0] & 0xff87 == 0x4780
                     for pos in range(offset+2,offset+12,2)), 'Expected Thumb call')
        else:
            need(any(struct.unpack_from('<I',out,pos)[0] & 0xfffffc1f == 0xd63f0000
                     for pos in range(offset+4,offset+48,4)), 'Expected AArch64 call')
        out[offset:offset+len(new)] = new
        changes.append(dict(method=name, file_offset=offset, before=code, after=mapped(code)))
    restored = bytearray(out)
    for change in changes:
        pos = change['file_offset']
        orig = instruction(bits,change['before'])
        need(restored[pos:pos+len(orig)]==instruction(bits,change['after']), 'Bad readback')
        restored[pos:pos+len(orig)] = orig
    need(restored == original and len(changes) == 14, 'Changes outside the proxy')
    return bytes(out), changes

def layout(raw):
    marker = b'    {4, "hw", "system/lib64/hw", 0, 1},\n'
    entries = b''.join(('    {4, "'+COPIES[n]+'", "'+CLIENT_FILES[n]+'", 1, 1},\n').encode() for n in (64,32))
    need(raw.count(marker) == 1 and all(k.encode() not in raw for k in COPIES.values()), 'Unexpected layout')
    return raw.replace(marker,marker+entries)
