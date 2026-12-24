# SPDX-License-Identifier: GPL-3.0-or-later
"""The carrier devices a sheet leaves out, and the lines that name them.

A carrier device is a ``carrier_macro`` component of a .chiplet: a device of the
carrier's technology package (``device``) with its values. The file does not hold
its terminals, so chiplet_to_kicad_sch.py draws no symbol for it; the sheet
names each one below the drawing instead (``lines``).

That is only true to the design while no net reaches a device, so one on a net
is refused, as is one with ``io_pads`` or one the sheet cannot name. A blank
sheet has no place to name them, so a handout refuses every file that has any.
"""

from typing import List, NamedTuple, Tuple

from sexpr import sanitize_sexpr_token
from sheet_rules import IDENT_RULE, is_ident, refusal

TYPE = "carrier_macro"


class CarrierDevice(NamedTuple):
    id: str
    device: str


def _is_device_name(value) -> bool:
    """Whether KiCad and an SVG both show ``value`` as it is. KiCad reads a brace
    as markup (``${X}``, ``a_{b}``, ``{slash}``), and an SVG holds no control
    character, which ``isprintable`` leaves out."""
    return (isinstance(value, str) and bool(value.strip()) and value.isprintable()
            and "{" not in value and sanitize_sexpr_token(value) == value)


def refusals(components: List[dict], on_net: List[Tuple[str, str, str]],
             sheet: bool) -> List[dict]:
    """Why the carrier devices ``components`` cannot be left out. ``on_net`` holds
    each connection to one, (net, device id, terminal); without ``sheet`` a
    handout is written, not a sheet."""
    if not components:
        return []
    if not sheet:
        ids = ", ".join(c["id"] for c in components)
        return [refusal(
            "carrier_entries_not_handled",
            f"gds_to_kicad: this file has carrier entries ({ids}), which gds_to_kicad "
            f"does not handle yet; it refuses the file rather than leave them out")]
    out = []
    for comp in components:
        cid, device = comp["id"], comp.get("device")
        if not is_ident(cid):
            out.append(refusal(
                "unmappable_name", f"carrier device id {cid!r} is not a {IDENT_RULE}",
                component=cid, field="component", value=cid))
        if not _is_device_name(device):
            out.append(refusal(
                "malformed_chiplet",
                f"carrier device {cid} has no usable device name (device: {device!r}), so "
                f"the sheet cannot say what it leaves out.", component=cid, field="device"))
        if comp.get("io_pads"):
            out.append(refusal(
                "carrier_device_on_net",
                f"{cid} is a carrier device and has io_pads. The connection sheet does not "
                f"draw carrier devices, so the nets of these pads would be missing from it. "
                f"Remove io_pads from {cid} to draw the sheet.", component=cid))
    for net, cid, pin in on_net:
        out.append(refusal(
            "carrier_device_on_net",
            f"net {net} connects {cid}.{pin}, and {cid} is a carrier device. The "
            f"connection sheet does not draw carrier devices, so this connection would be "
            f"missing from it. Take {cid}.{pin} off the net to draw the sheet.",
            net=net, component=cid, terminal=pin))
    return out


def lines(devices: List[CarrierDevice]) -> List[str]:
    """A heading, then one line per device; empty when there is none."""
    if not devices:
        return []
    said = ("1 device on the interposer. It is" if len(devices) == 1 else
            f"{len(devices)} devices on the interposer. They are")
    return [f"Not drawn on this sheet: {said} not connected to any net.",
            *(f"{d.id}: {d.device}" for d in devices)]
