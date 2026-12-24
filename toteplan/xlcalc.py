"""A small spreadsheet calculator: reads the formulas out of an .xlsx file and works them out.

It knows only what our workbook uses (+ - * / comparisons, IF MAX MIN SQRT INT ROUNDUP SUM TEXT-free) and
nothing about how the workbook was made, so it can check that the file really computes what planner.py says.
"""
from __future__ import annotations

import math
import re

from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import Token
from openpyxl.utils import range_boundaries


def _roundup(v, digits=0):
    k = 10 ** int(digits)
    return math.copysign(math.ceil(abs(v) * k), v) / k


def _flat(args):
    for a in args:
        if isinstance(a, list):
            yield from (v for v in a if isinstance(v, (int, float)) and not isinstance(v, bool))
        else:
            yield a


FUNCTIONS = {
    "IF": lambda c, a, b=lambda: False: a() if c() else b(),
    "MAX": lambda *a: max(_flat([f() for f in a])),
    "MIN": lambda *a: min(_flat([f() for f in a])),
    "SUM": lambda *a: sum(_flat([f() for f in a])),
    "SQRT": lambda a: math.sqrt(a()),
    "INT": lambda a: math.floor(a()),
    "ROUNDUP": lambda a, b=lambda: 0: _roundup(a(), b()),
}


class Workbook:
    def __init__(self, book):
        self.book = book
        self.values: dict = {}
        self.code: dict = {}

    def set(self, sheet: str, cell: str, value) -> None:
        self.book[sheet][cell] = value
        self.values.clear()
        self.code.pop((sheet, cell), None)

    def get(self, sheet: str, cell: str):
        key = (sheet, cell)
        if key in self.values:
            v = self.values[key]
            if v is Ellipsis:
                raise ValueError(f"circular reference at {sheet}!{cell}")
            return v
        raw = self.book[sheet][cell].value
        if isinstance(raw, str) and raw.startswith("="):
            self.values[key] = Ellipsis
            if key not in self.code:
                self.code[key] = eval("lambda R, F: " + self._python(raw, sheet), {"__builtins__": {}})  # noqa: S307 - our own file
            raw = self.code[key](self._ref, FUNCTIONS)
        elif raw is None:
            raw = 0
        self.values[key] = raw
        return raw

    def _ref(self, sheet: str, ref: str):
        if ":" not in ref:
            return self.get(sheet, ref)
        c0, r0, c1, r1 = range_boundaries(ref)
        ws = self.book[sheet]
        return [self.get(sheet, ws.cell(r, c).coordinate) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)]

    @staticmethod
    def _python(formula: str, home: str) -> str:
        """Translate one formula. Function arguments become lambdas, so that IF only works out the branch it needs."""
        out, funcs = [], []
        for t in Tokenizer(formula).items:
            v, k, s = t.value, t.type, t.subtype
            if k == Token.WSPACE:
                continue
            if k == Token.OPERAND:
                if s == Token.NUMBER:
                    out.append(repr(float(v)))
                elif s == Token.TEXT:
                    out.append(repr(v[1:-1].replace('""', '"')))
                elif s == Token.LOGICAL:
                    out.append(v.capitalize())
                elif s == Token.RANGE:
                    sheet, _, ref = v.rpartition("!")
                    out.append(f"R({(sheet.strip(chr(39)) or home)!r}, {ref.replace('$', '')!r})")
                else:
                    raise ValueError(f"unsupported operand {v!r}")
            elif k == Token.FUNC and s == Token.OPEN:
                out.append(f"F[{v[:-1].upper()!r}](lambda: (")
                funcs.append(True)
            elif k == Token.FUNC:
                out.append("))")
                funcs.pop()
            elif k == Token.SEP:
                out.append("), lambda: (")
            elif k == Token.PAREN:
                out.append(v)
            elif k in (Token.OP_IN, Token.OP_PRE):
                out.append({"=": "==", "<>": "!=", "^": "**"}.get(v, v))
            else:
                raise ValueError(f"unsupported token {v!r}")
        return re.sub(r"\s+", " ", " ".join(out))


def formula_cells(book) -> list[tuple[str, str]]:
    return [(ws.title, c.coordinate) for ws in book for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
