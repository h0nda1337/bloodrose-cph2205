"""Read the saved ColorOS Image and snapshot to identify the battery property's actual owner."""

from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "kernel-reference/sd-static-01"))
from inspect_stock_msdc import EXPECTED, IMAGE, find_symbols
sys.path.insert(0, str(ROOT / "kernel-reference/cph2205-i2c0-transport-dt-01"))
from prepare_transport_overlay import runtime_fdt


def report():
    data = IMAGE.read_bytes()
    if sha256(data).hexdigest() != EXPECTED:
        raise ValueError("Unexpected stock kernel")
    snapshot_path = ROOT / "health-cph2205-01/coloros-f72-read-01.json"
    snapshot = json.loads(snapshot_path.read_text())
    names, addresses, base, anchors = find_symbols(data)
    if not anchors["all_markers_equal"] or not anchors["linux_banner_anchor_verified"]:
        raise ValueError("Stock kallsyms validation failed")
    offsets = {name: va - base for name, va in zip(names, addresses)}
    attributes = offsets["dpower_supply_attrs"]
    callback = offsets["Toplus_battery_get_property"]
    # This specific stock ELF dispatches the first 47 properties through an
    # unsigned-byte table. Pin the function and validate each encoded target.
    if callback != 0xe72d70 or struct.unpack_from("<I", data, callback + 0x58)[0] != 0xd61f0140:
        raise ValueError("Unexpected stock property dispatch")
    expected = {"voltage_now": (12, 0xe72e6c), "current_now": (17, 0xe72e7c),
                "charge_full": (24, 0xe72e94), "charge_counter": (28, 0xe72f28),
                "capacity": (42, 0xe72f58), "temp": (46, 0xe72f90)}
    branches = {}
    for name, (index, expected_address) in expected.items():
        start = struct.unpack_from("<Q", data, attributes + index * 32)[0] - base
        prop = data[start:data.index(0, start)].decode()
        addr = 0xe72dcc + 4 * data[0x1997fd4 + index]
        if prop != name or addr != expected_address:
            raise ValueError(f"Unexpected property or dispatch entry: {name}")
        branches[name] = {"property_index_from_compiled_sysfs_names": index, "case_image_offset": hex(addr)}
    calls = {}
    for off, name in [(0xe28e78, "Toplus_battery_get_property"),
                      (0xe72e8c, "Toplus_gauge_get_prev_batt_current"),
                      (0xe72ffc, "Toplus_gauge_get_batt_current")]:
        insn = struct.unpack_from("<I", data, off)[0]
        jump = insn & 0x3ffffff
        target = off + 4 * (jump - (1 << 26) if jump & (1 << 25) else jump)
        if insn >> 26 != 0b100101 or target != offsets[name]:
            raise ValueError(f"Unexpected call at {off:x}")
        calls[hex(off)] = {"target_symbol": name[1:], "target_image_offset": hex(target)}
    source_summary = {key: value["values"] for key, value in snapshot["power_supplies"].items()}
    battery = source_summary["battery"]
    fdt = runtime_fdt()
    node = "/soc/pwrap@1000d000/main_pmic/mtk_gauge"
    with TemporaryDirectory() as temp:
        dt = Path(temp) / "saved-fdt"
        dt.write_bytes(fdt)
        variant = subprocess.check_output(["fdtget", "-t", "u", dt, node, "FUELGAGUE_APPLY"], text=True).strip()
    operations = offsets["dbattery_meter_fg_30_gauge"]
    selected = {0: "tmeter_fg_30_get_battery_mvolts", 144: "tmeter_fg_30_get_average_current",
                232: "tmeter_fg_30_get_average_current"}
    for slot, name in selected.items():
        if struct.unpack_from("<Q", data, operations + slot)[0] - base != offsets[name]:
            raise ValueError("Unexpected battery gauge operation table")
    return {"model": snapshot["properties"]["ro.product.model"], "kernel": snapshot["kernel"],
            "ota": snapshot["properties"]["ro.build.version.ota"],
            "snapshot_sha256": sha256(snapshot_path.read_bytes()).hexdigest(), "stock_Image_sha256": EXPECTED,
            "input_kind": "Cached original boot Image and separately collected read-only snapshot",
            "kallsyms_count": anchors["count"], "stock_property_dispatch": branches, "compiled_calls": calls,
            "saved_recovery_fdt_sha256": sha256(fdt).hexdigest(), "board_gauge_node": node,
            "FUELGAGUE_APPLY": int(variant), "cached_stock_FG30_operations": selected,
            "observed_supplies": source_summary, "framework_battery": snapshot["framework_battery"],
            "stock_voltage_integer_divided_by_1000": int(battery["voltage_now"]) // 1000,
            "framework_voltage_observed": int(snapshot["framework_battery"]["voltage"]),
            "battery_temperature_degC": int(battery["temp"]) / 10,
            "voltage_uV_expected_if_provider_is_mV": int(battery["voltage_now"]) * 1000,
            "current_uA_expected_if_Oplus_provider_is_charging_negative_mA": -int(battery["current_now"]) * 1000,
            "last_two_fields_are_interface_contract_predictions": True}


if __name__ == "__main__":
    evidence = report()
    with (HERE / "coloros-source-contract.json").open("x") as destination:
        json.dump(evidence, destination, indent=2)
        destination.write("\n")
