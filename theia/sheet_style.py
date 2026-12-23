"""Cell styles and geometry from the worksheet's existing OOXML stream."""

import re
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from openpyxl.styles.colors import COLOR_INDEX


@dataclass(frozen=True, slots=True)
class CellStyle:
    fill: str | None = None
    ink: str | None = None
    bold: bool = False
    italic: bool = False
    size: float = 11
    align: str = ""
    wrap: bool = False
    borders: tuple[str, ...] = ()


@dataclass
class SheetLayout:
    # Geometry and styles are zero-based like the view, independent of number format overrides.
    cells: dict[tuple[int, int], CellStyle] = field(default_factory=dict)
    widths: dict[int, int] = field(default_factory=dict)
    heights: dict[int, int] = field(default_factory=dict)
    freeze: tuple[int, int] | None = None
    grid: bool = True


def read_styles(styles, archive) -> list[CellStyle]:
    theme = {}
    if "xl/theme/theme1.xml" in archive.namelist():
        root = ET.fromstring(archive.read("xl/theme/theme1.xml"))
        for entry in root.findall(".//{*}clrScheme/*"):
            if len(entry):
                theme[entry.tag.split("}")[-1]] = entry[0].get("lastClr") or entry[0].get("val")
    keys = ["lt1", "dk1", "lt2", "dk2", *(f"accent{i}" for i in range(1, 7)), "hlink", "folHlink"]

    def color(element):
        if element is None:
            return None
        rgb = element.get("rgb")
        if "indexed" in element.attrib:
            index = int(element.get("indexed"))
            if 0 <= index < len(COLOR_INDEX):
                rgb = COLOR_INDEX[index]
        if "theme" in element.attrib:
            index = int(element.get("theme"))
            if 0 <= index < len(keys):
                rgb = theme.get(keys[index])
        if not rgb or len(rgb) not in (6, 8):
            return None
        tint = float(element.get("tint", "0"))
        channels = bytes.fromhex(rgb[-6:])
        return "#" + "".join(f"{round(c * (1 - abs(tint)) + 255 * max(0, tint)):02x}" for c in channels)

    fonts = styles.findall("{*}fonts/{*}font")
    fills = styles.findall("{*}fills/{*}fill")
    borders = styles.findall("{*}borders/{*}border")

    def part(parts, xf, key):
        index = int(xf.get(key, "0"))
        return parts[index] if 0 <= index < len(parts) else ET.Element("empty")

    def enabled(font, attr):
        element = font.find("{*}" + attr)
        return element is not None and element.get("val") not in ("0", "false")

    result = []
    for xf in styles.findall("{*}cellXfs/{*}xf"):
        font = part(fonts, xf, "fontId")
        fill = part(fills, xf, "fillId").find("{*}patternFill[@patternType='solid']/{*}fgColor")
        border = part(borders, xf, "borderId")
        alignment = xf.find("{*}alignment")
        align = alignment.attrib if alignment is not None else {}
        size = font.find("{*}sz")
        result.append(
            CellStyle(
                fill=color(fill),
                ink=color(font.find("{*}color")),
                bold=enabled(font, "b"),
                italic=enabled(font, "i"),
                size=float(size.get("val", "11")) if size is not None else 11,
                align=align.get("horizontal", ""),
                wrap=align.get("wrapText") in ("1", "true"),
                borders=tuple(edge.tag.split("}")[-1] for edge in border if edge.get("style")),
            )
        )
    return result


_CHANGE = re.compile(
    r"差額|差率|差分|差異|差$|差[ （(]|増減|成長率|変化|変動率|騰落|乖離|前年比|前年同期比|前期比|前月比|Δ|"
    r"\b(?:change|growth|delta|variance|yoy|qoq|mom|upside|downside)\b",
    re.IGNORECASE,
)


def _change_label(text):
    return isinstance(text, str) and len(text) < 90 and bool(_CHANGE.search(text.strip()))


class ChangeLabels:
    """Look up change headings without walking all the numeric cells or expanding Arrow arrays."""

    def __init__(self, model):
        self.model = model
        self.rows = {}
        self.columns = {}
        freeze = getattr(getattr(model, "layout", None), "freeze", None)
        self.header = freeze[0] if freeze and freeze[0] else 4

    def matches(self, row, col):
        if row not in self.rows:
            self.rows[row] = _change_label(self.model.raw_value(row, 0))
        if col not in self.columns:
            self.columns[col] = any(
                _change_label(self.model.raw_value(r, col)) for r in range(min(self.header, self.model.rowCount()))
            )
        return self.rows[row] or (col > 0 and self.columns[col])
