# SPDX-License-Identifier: GPL-3.0-or-later
"""What chiplet_to_kicad_sch.py and the modules it calls share: the rule for a
component id on a sheet, and the form of a refusal. It imports none of them."""

from _vendor.chiplet_format_io.sheet_names import is_sheet_name

#: How a refusal states the rule of is_ident.
IDENT_RULE = "plain [A-Za-z0-9_.+-] name"


def is_ident(value) -> bool:
    """Whether ``value`` can be a component id, top cell or project name: the rule
    of a sheet name, without its [N] subscripts."""
    return is_sheet_name(value) and "[" not in value


def refusal(code: str, message: str, **where) -> dict:
    return {"code": code, "message": message, **where}
