# SPDX-License-Identifier: GPL-3.0-or-later
"""The frames every KiCad file this tool writes shares: the sheet around its
items, its paper, a symbol placed on it, a symbol library and its table.

The system sheet, the setup sheets and both handouts draw their own content;
this module only frames it, so a change to the file format is made once.
Every uuid is given by the caller, so the output stays byte-stable.
"""
import math
from typing import Iterable, List, Tuple

import sexpr_io as sx
from sexpr import sanitize_sexpr_token

GENERATOR = "chiplet_to_kicad_sch"

# KiCad 9.0 schematic format. Newer KiCad (the 9.99 fork in the tools image)
# reads it; a 9.0 install could not open a 9.99-versioned file. The one
# exception is a handout die with tied rails: its symbol states
# duplicate_pin_numbers_are_jumpers, which 9.0 cannot parse, so that library
# and any sheet caching the symbol open only in the tools image's KiCad.
SCH_VERSION = "20250114"
GENERATOR_VERSION = "9.0"
SYM_LIB_VERSION = "20241209"
LIB_TABLE = "sym-lib-table"
_PAPERS = (("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420),
           ("A1", 841, 594), ("A0", 1189, 841))


def q(value) -> sx.Quoted:
    """``value`` as a quoted token."""
    return sx.Quoted(sanitize_sexpr_token(value))


def paper(width: float, height: float) -> list:
    """The smallest ISO paper the page fits, else a user size rounded up to 10 mm."""
    for name, w, h in _PAPERS:
        if width <= w and height <= h:
            return ["paper", q(name)]
    return ["paper", q("User"), *(sx.num(math.ceil(round(v / 10, 6)) * 10)
                                  for v in (width, height))]


def title_block(title: str, *comments: Tuple[str, str]) -> list:
    """The title block: ``title``, then each (number, text) comment."""
    return ["title_block", ["title", q(title)],
            *(["comment", n, q(text)] for n, text in comments)]


def sheet(uuid: str, paper: list, title: list, lib_symbols: Iterable[list],
          items: Iterable[list]) -> list:
    """A root sheet, uuid ``uuid``, caching ``lib_symbols`` and holding ``items``."""
    return ["kicad_sch",
            ["version", SCH_VERSION],
            ["generator", q(GENERATOR)],
            ["generator_version", q(GENERATOR_VERSION)],
            ["uuid", q(uuid)],
            paper,
            title,
            ["lib_symbols", *lib_symbols],
            *items,
            ["sheet_instances", ["path", q("/"), ["page", q("1")]]],
            ["embedded_fonts", "no"]]


def placed(lib_id: str, at: Tuple[float, float], uuid: str, props: List[list],
           pins: Iterable[Tuple[str, str]], *, project: str, sheet_uuid: str, ref: str,
           sim: bool = True, bom: bool = True) -> list:
    """Symbol ``lib_id`` placed at ``at`` with its ``props`` and its ``pins``
    as (number, uuid), on the root sheet ``sheet_uuid`` of ``project`` as ``ref``."""
    x, y = at
    return ["symbol", ["lib_id", q(lib_id)],
            ["at", sx.num(x), sx.num(y), "0"],
            ["unit", "1"],
            ["exclude_from_sim", "no" if sim else "yes"], ["in_bom", "yes" if bom else "no"],
            ["on_board", "yes"], ["dnp", "no"],
            ["uuid", q(uuid)],
            *props,
            *(["pin", q(number), ["uuid", q(pin_uuid)]] for number, pin_uuid in pins),
            ["instances", ["project", q(project),
                           ["path", q(f"/{sheet_uuid}"),
                            ["reference", q(ref)], ["unit", "1"]]]]]


def symbol_library(symbols: List[list]) -> str:
    """A ``.kicad_sym`` library holding ``symbols``."""
    return sx.dumps(["kicad_symbol_lib", ["version", SYM_LIB_VERSION],
                     ["generator", q(GENERATOR)],
                     ["generator_version", q(GENERATOR_VERSION)], *symbols]) + "\n"


def lib_table(*libs: Tuple[str, str, str]) -> str:
    """A ``sym-lib-table`` naming each ``(lib, file, descr)`` by ``${KIPRJMOD}``."""
    return sx.dumps(["sym_lib_table", ["version", "7"],
                     *(["lib", ["name", q(lib)], ["type", q("KiCad")],
                        ["uri", q(f"${{KIPRJMOD}}/{lib_file}")], ["options", q("")],
                        ["descr", q(descr)]] for lib, lib_file, descr in libs)]) + "\n"
