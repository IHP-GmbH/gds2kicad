# SPDX-License-Identifier: GPL-3.0-or-later
"""The stamp of a handout drawn from a source file.

packaging-flow computes the stamp over the source file's sheet fields and
writes it into the file's classic view; the handout writes it, as given, in
title-block comment 2 of its sheet, and the classic reader copies it from
there into the form's ``front_end.sheet_digest``. Neither side here computes or compares it.
A stamp reads ``sheet-digest/<version>:<64 lower-case hex digits>``; which
versions are known is packaging-flow's to say, so any version is written and
read as given. Comment 1 stays the generated sheet's base digest: the two never
share a sheet.

KiCad keeps a title-block comment when it saves the sheet again, so the stamp
survives an edit; it rewrites ``generator_version``, so that is no place for
it.
"""
import re
from typing import Optional, Tuple

import sexpr_io as sx

COMMENT = "2"
_STAMP = re.compile(r"sheet-digest/[1-9][0-9]*:[0-9a-f]{64}")


def is_stamp(value) -> bool:
    return isinstance(value, str) and _STAMP.fullmatch(value) is not None


def not_a_stamp(value) -> str:
    """Why a view's ``stamp`` is refused, a ``malformed_view`` reason."""
    return (f"its stamp {value!r} is not a stamp. A stamp reads sheet-digest/<version>:<64 "
            "lower-case hex digits>")


def comment(tree) -> Optional[str]:
    """Title-block comment 2 of a parsed sheet, or None: the last title block
    and its last comment 2, as KiCad keeps them (parseTITLE_BLOCK)."""
    blocks = sx.find_all(tree, "title_block")
    found = next((c for c in reversed(sx.find_all(blocks[-1], "comment") if blocks else [])
                  if len(c) > 2 and str(c[1]) == COMMENT), None)
    return str(found[2]) if found is not None else None


def read(tree, sheet) -> Tuple[Optional[str], Optional[str]]:
    """``(stamp, note)`` of a parsed sheet named ``sheet``: the stamp when
    comment 2 is one; a note when comment 2 holds anything else, and the sheet
    then reads as one without a stamp."""
    value = comment(tree)
    if not value:
        return None, None
    if is_stamp(value):
        return value, None
    return None, (f"Title-block comment 2 of {sheet} is {value!r}, which is not a stamp. "
                  "The sheet is read as a sheet without a stamp: the import takes its base "
                  "from the file's record of past imports, not from the sheet.")
