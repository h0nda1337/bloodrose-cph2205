"""Comparación local del compositor 31p/31q, sin utilizar el teléfono."""
from hashlib import sha256
from verificar_sinc import WORK, record, load, require
import json

P = WORK/'physical-ui-gpu-31p'
Q = WORK/'physical-ui-gpu-31q'
PP = ('3e0a36c091709f592f7d3f6b47e441d46fe58500cf341e4c0a49eecf62c48627',
      '33b94175a13f6df83291e6ff2794c8a7fe2d0e640142d64189dcd5a9f683a951')
QP = ('38b7577105b85c12533e79880509982bfb6c830b7d789d2d2a3705485f77beb4',
      '0782e1d63e30cb4e48986c5f2fda75dfadda9a83e08e1a373c89907cb0b6c91c')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inspect():
    a, before, m0 = record(P, *PP)
    b, after, m1 = record(Q, *QP)
    offline = load(Q/'offline-record.json','5dbd07f20ddb97c13cbb0a657909d2b639baac3ba40d74f7d47858adb3db9fc4')
    require(offline['graphics'] == QP[0] and offline['launcher'] == QP[1] and
            offline['host_runner'] == digest(Q/'trial31.py') and
            offline['original_gpu_31p'] == PP[0], 'Registro local 31q')
    for file,pin in offline['tests'].items():
        require(digest(Q/file) == pin, file)
    for case in ('dyn-13','dyn-14'):
        row = offline['arm64_qemu'][case]
        require(row['arm64'] and not row['gpu'] and row['missing_usc'] == (case == 'dyn-14'),
                'Referencia sin GPU física')
    require(a['display_report']['input_protocol'] == 'BRINPUT/6' and
            b['display_report']['input_protocol'] == 'BRINPUT/7', 'Protocolo')
    require(a['policy_sha256'] == b['policy_sha256'] ==
            '422f6d1ed289a803c608a037f36e677955133d1c8aea41143a6a69afdf6dc403', 'Política')
    require(a['power_source_sha256'] == b['power_source_sha256'], 'GPU')
    for key in ['f72','sync_config','idc_sha256','rro_sha256','primary']:
        require(before[key] == after[key], key)
    require([x['name'] for x,y in zip(m0['volumes'], m1['volumes'], strict=True)
             if x != y] == ['graphics'], 'Diferencia de volúmenes')
    x, y = before['inventory'], after['inventory']
    changed = sorted(name for name in y if x.get(name) != y[name])
    require(x.keys() == y.keys() and set(changed) == {after['primary'],'lib64/libbr_gles.so'},
            'Cambios de inventario inesperados')
    for name in changed:
        require({key for key in set(x[name]) | set(y[name]) if x[name].get(key) != y[name].get(key)}
                <= {'sha256','size'}, 'Metadatos')
    for folder, meta, report in [(P, before, a), (Q, after, b)]:
        flags = folder/'gpu_flags.py'
        require(digest(flags) == report['flags_sha256'], 'Generador de observación')
        require(b'sleep 26; report ' in flags.read_bytes(), 'Intervalo')
        require(digest(folder/'power_gpu.h') == report['power_source_sha256'], 'Fuente de arranque')
        for path,key in [('composer-02','hwc'),('renderer-01','renderer')]:
            build = load(folder/path/'build.json',meta[key])
            for name,pin in build.get('inputs',build.get('source',{})).items():
                require(digest(folder/name) == pin,name)
            for name,pin in build.get('sources',{}).items():
                require(digest(folder/path/name) == pin,name)
            for name,pin in build['files'].items():
                rel = meta['primary'] if key == 'hwc' else 'lib64/'+name
                require(pin == digest(folder/path/name) == meta['inventory'][rel]['sha256'], name)
    require(b['second_sample'].startswith('26 second pause'), 'Descripción del 31q')
    require(b'br_compose_retained_v2' in (Q/'renderer-01/libbr_gles.so').read_bytes() and
            b'br_compose_retained_v2' in (Q/'composer-02'/after['primary'].split('/')[-1]).read_bytes(),
            'Acuerdo del servicio y la biblioteca')
    require(b'br31q %u %u %u %u %u %u' in (Q/'composer-02'/after['primary'].split('/')[-1]).read_bytes(),
            'Contadores')
    return dict(different=changed, version='BRINPUT/7', sampling_pause_s=26,
                power_unchanged=True, policy_unchanged=True, kernel=31)


def measurement():
    from comparar_interfaz import wire
    cap = WORK/'physical-kernel31-glesq-20261224T032632Z'/'capture'
    st = load(cap/'staged.json')
    require(st['passed'] and st['staged'] and st['verified'] == st['mounted'] == 5 and
            st['wire_digest'] == load(Q/'launcher-01/compile.json', QP[1])['provisional_bundle_sha256'],
            'Carga en RAM')
    magic, wa, wb, reader, num, dropped, down, up = wire(
        cap, 'input-wire.bin', '105d8472d0bb2286ca357fe4f6388a2cd1a3191a5fb054cc35c8e97586b8d2f1', b'BRINPUT/7', 8)
    touch = wire(cap, 'touch-wire.bin',
                 '5256ba26b18001959ed2c40bb9f4af24ab179bc02c7c7b1b3619f61f5192e4ff', b'BRTCH/2', 16)
    require(magic == 0x42524931 and reader & 256 and num == 96 and not dropped and down == up == 9 and
            touch[:2] == [1112691761, 2] and touch[8:14] == [down, up, 0, 0, 0, 1], 'Táctil')
    result = []
    for word in (wa,wb):
        require(word >> 28 == 8 and word & 15 == 15 and not word & 128, 'Estado del asistente')
        n = (word >> 8) & 1023
        cost = ((word >> 24) & 15)*8
        code = ((word >> 4) & 7) + 8*((word >> 21) & 7)
        require(0 < n < 1023 and 1 <= code <= 50 and cost < 120, 'Contador recortado')
        # code = 1 + floor(50 * omitted_rows / (2400 * n))
        lo = (code-1)*2
        total = n*2400
        lower = (total*(code-1)+49)//50
        upper = (total*code+49)//50
        result.append(dict(frames=n, mean_ms_half_open=[cost,cost+8],
                           avoided_pct_half_open=[lo,lo+2],
                           avoided_rows_half_open=[lower,upper],
                           avoided_bytes_inclusive=[lower*4320,(upper-1)*4320]))
    require([r['frames'] for r in result] == [73,128], 'Progreso')
    return result


if __name__ == '__main__':
    print(json.dumps(dict(build=inspect(), samples=measurement()),indent=2))
