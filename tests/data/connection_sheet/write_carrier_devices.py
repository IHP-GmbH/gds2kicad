# SPDX-License-Identifier: GPL-3.0-or-later
"""Write carrier_devices.chiplet with chiplet-spec's own writer.

The dies, nets and pads are carrier_system's; C1 and X2 are two devices of a made-up
carrier package, on no net. Last run with chiplet-spec 1.43.0:

    PYTHONPATH=<chiplet-spec>/description/src python write_carrier_devices.py

The stored sheet prints this file's sha256, so render it again after a rewrite.
"""
import json
from pathlib import Path

from chiplet_system_description.builder import SystemBuilder
from chiplet_system_description.elaborate import emit
from chiplet_system_description.model import (
    Die, DiePin, Dimensions, InterfaceDefinition, Interposer, InterposerIoPad,
    PlacedDevice, Port, Position, Role, Technology)

HERE = Path(__file__).resolve().parent
PADS = [("J_VDD", "VDD", 100.0, 500.0), ("J_S0", "sig0", 1900.0, 600.0),
        ("J_P", "probe", 1000.0, 950.0), ("J_EXT", "ext", 1000.0, 50.0),
        ("J_NC", "", 1900.0, 400.0)]
LINK = InterfaceDefinition("two-wire", lane_count=2)


def die(inst, top_cell, role, lanes):
    pins = json.loads((HERE / "carrier_system" / f"{inst}.pins.json").read_text())["pins"]
    return Die(top_cell, "test_die", top_cell, Dimensions(400.0, 400.0, 100.0),
               tuple(DiePin(p["name"], x_um=p["center_x_dbu"] / 1000,
                            y_um=p["center_y_dbu"] / 1000) for p in pins),
               (Port("link", LINK, role, lanes),))


def main():
    system = SystemBuilder("sys", Interposer(
        "test_carrier", "CARRIER", Dimensions(2000.0, 1000.0, 13.83), Position(1000.0, 500.0),
        tuple(InterposerIoPad(i, net, Position(x, y), 80.0, 80.0) for i, net, x, y in PADS)))
    system.add_technology(Technology("test_carrier", "a made-up carrier package",
                                     package_revision="1"))
    system.add_technology(Technology("test_die", "a made-up die process"))
    system.add_die(die("U1", "DIE_A", Role.MANAGER, ("A0", "A1")), "U1", Position(500.0, 700.0))
    system.add_die(die("U2", "DIE_B", Role.SUBORDINATE, ("B0", "B1")), "U2",
                   Position(1500.0, 700.0))
    system.add_device(PlacedDevice("C1", "tst_cap", {"w": 10.0, "l": 5.0},
                                   {"PLUS": "TopMetal1", "MINUS": "Metal4"},
                                   Position(500.0, 300.0)))
    system.add_device(PlacedDevice("X2", "tst_shunt", {}, {"A": "TopMetal1"},
                                   Position(700.0, 300.0), rotation_z=90.0))
    system.connect(("U1", "link"), ("U2", "link"), net_prefix="sig")
    system.tie("U1", "NC1", "probe")
    system.supply("VDD", [("U1", "VDD1"), ("U1", "VDD2"), ("U2", "VDD")])
    emit(system.build(), HERE / "carrier_devices.chiplet")


if __name__ == "__main__":
    main()
