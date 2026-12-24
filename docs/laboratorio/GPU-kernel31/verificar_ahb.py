"""Comprobación local de las medidas del 31p y ColorOS. No usa ADB."""
from pathlib import Path
import hashlib
import json


ROOT = Path(__file__).resolve().parents[3] / 'work' / 'bloodrose'
CONTROL = ROOT / 'graphics-ahb-formats-31'
RUN = ROOT / 'physical-kernel31-glesp-20261224T030119Z'


def check(value):
    if not value:
        raise ValueError("La evidencia no corresponde al ensayo de referencia")


def read(p, sha):
    buf = p.read_bytes()
    check(hashlib.sha256(buf).hexdigest() == sha)
    return buf


def validate():
    trial = json.loads(read(RUN/'verification.json', 'fa083cb0db6d90e8f181e7bced5bbb415e6eca2b48ab67c98762104504706ac9'))
    check(trial['variant'] == 'gpu-31p' and trial['kernel_build'] == 31)
    check(trial['write_target'] == 'recovery' and trial['coloros_return'])
    check(trial['gpu_proof']['counter_increased_while_setup_visible'])
    check(not trial['gpu_proof']['hwui_app_acceleration_verified'])
    check(not trial['gpu_proof']['zero_copy'])
    cuts = [trial['dispatch'][key] for key in ('android_a','android_b')]
    for row in cuts:
        check(row['log'] and row['wizard_layer'] and row['wizard_resumed'])
        check(row['ahb'] == 'not_importable' and row['import_tested'] is False)
        check(row['mean_cost_floor_ms'] == 96 and not row['cost_clipped'])
        check(not row['shown_clipped'])
    check([row['shown'] for row in cuts] == [64, 114])
    read(CONTROL / 'format_query.c', 'f286c2585bf44a9649f108fe4bb0699c985a6e1b05ad5c847b2378ef5df9cfb2')
    read(CONTROL / 'format-query-01', 'b603ecce330c8b53a78449e931be121050ab8740598f7de1d02a6b0fa5992b84')
    read(CONTROL / 'stock_check.py', 'c0cfc060c738c1e665dca69311e33f84e9350a0737b79e0ec558ddedf7b99201')
    test = json.loads(read(CONTROL/'stock-01.json',
                           '4a54274bdfc50fb820e97f178ac26f5c7e52a0d0551490b844aad755598155d1'))
    check(test['target'] == 'CPH2205 ColorOS F.72' and test['driver'] == 5776728)
    check(test['removed'] and test['normal_after'] and test['physical_device_only'])
    check(test['api'] == 4198531 and test['ahb_rev'] == 3)
    check(len(test['rows']) == 48)
    for n, item in enumerate(test['rows']):
        fmt, usage, chain = n//16, (n//4)%4, n%4
        check([item['fmt'], item['usage'], item['chain']] == [fmt, usage, chain])
        check(item['result'] == 0 and item['fits'])
        check(item['features'] == (7 if chain else 0))
        check(item['compatible'] is False)
        check(item['usage_summary'] == (3 if chain > 1 else 0))
    return dict(guest_added_frames=cuts[1]['shown']-cuts[0]['shown'],
                guest_status=cuts[0]['ahb'], stock_baseline=12,
                stock_external=36, stock_importable_bit=36, stock_compatible_ahb=0,
                stock_usage_replies=24, stock_binary_removed=True,
                buffer_import_tested=False)


if __name__ == '__main__':
    print(json.dumps(validate(), indent=2))
