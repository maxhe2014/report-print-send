# Copyright 2026 metaodoo.com
# License OPL-1 (https://www.odoo.com/documentation/17.0/legal/licenses.html).

"""Runtime extensions for the ZPL II generator of ``printer_zpl2``.

The base addon is left untouched: these hooks add the custom font, Data
Matrix and text truncation features used by our labels without copying
the AGPL code of ``printer_zpl2`` into this module.
"""

import json

from odoo.addons.printer_zpl2.models import zpl2

from .qr_matrix import IMAGE_MARKER, build_bitmap_command, build_matrix

FONT_CUSTOM = "@"
BARCODE_QR_CODE_CUSTOM = "qr_code_custom"
BARCODE_DATA_MATRIX = "datamatrix"
# Context key set by the label generator, so that ``component[key]`` only
# exposes generator-specific values while printing, never to ``read()``.
ZPL2_GENERATION_CONTEXT = "zpl2_generation"

# The ZPL QR data field only accepts two switches in front of the data:
# ``<error correction level><data input mode>,``. The QR version is chosen by
# the printer encoder from the data; writing anything else there (a version
# number for instance) makes it part of the encoded data.
QR_DATA_INPUT_AUTOMATIC = "A"

_ORIG_FONT_FORMAT = zpl2.Zpl2._font_format
_ORIG_BARCODE_FORMAT = zpl2.Zpl2._barcode_format
_ORIG_FONT_DATA = zpl2.Zpl2.font_data
_ORIG_BARCODE_DATA = zpl2.Zpl2.barcode_data


def _truncate_block_text(data, field_format):
    """Truncate text so that it fits the configured block dimensions."""
    if not isinstance(data, str) or not data:
        return data

    block_width = field_format.get(zpl2.ARG_BLOCK_WIDTH, 0)
    block_lines = field_format.get(zpl2.ARG_BLOCK_LINES, 1)
    block_spaces = field_format.get(zpl2.ARG_BLOCK_SPACES, 0)
    font_height = field_format.get(zpl2.ARG_HEIGHT, 12)

    if block_width <= 0 or block_lines <= 0:
        return data

    chinese_chars = sum(1 for char in data if ord(char) > 127)
    english_chars = len(data) - chinese_chars

    base_width_factor = font_height / 12.0
    chinese_char_width = 16 * base_width_factor
    english_char_width = 8 * base_width_factor

    total_width = (
        chinese_chars * chinese_char_width + english_chars * english_char_width
    )
    avg_char_width = total_width / len(data) if data else 10 * base_width_factor

    space_factor = 1.0 - (block_spaces * 0.05)
    effective_block_width = block_width * max(0.7, space_factor)

    chars_per_line = max(1, int(effective_block_width / avg_char_width * 0.9))
    max_chars = chars_per_line * block_lines

    if len(data) <= max_chars:
        return data

    keep_chars = max(1, max_chars - 1)
    return data[:keep_chars] + "..."


def _font_format(self, font_format):
    font = font_format.get(zpl2.ARG_FONT) or ""
    if isinstance(font, str) and font.startswith(FONT_CUSTOM):
        name = font[len(FONT_CUSTOM) :]
        orientation = font_format.get(
            zpl2.ARG_ORIENTATION, zpl2.ORIENTATION_NORMAL
        )
        height = self._enforce(font_format.get(zpl2.ARG_HEIGHT, 10), minimum=10)
        width = self._enforce(font_format.get(zpl2.ARG_WIDTH, 10), minimum=10)
        return f"^A@{orientation},{height},{width},{name}"
    return _ORIG_FONT_FORMAT(self, font_format)


def _barcode_format(self, barcode_type, barcode_format):
    if barcode_type == BARCODE_QR_CODE_CUSTOM:
        return _ORIG_BARCODE_FORMAT(
            self, zpl2.BARCODE_QR_CODE, barcode_format
        )
    if barcode_type == BARCODE_DATA_MATRIX:
        orientation = barcode_format.get(
            zpl2.ARG_ORIENTATION, zpl2.ORIENTATION_NORMAL
        )
        height = barcode_format.get(zpl2.ARG_HEIGHT) or 5
        quality = barcode_format.get(zpl2.ARG_SECURITY_LEVEL) or 200
        columns = barcode_format.get(zpl2.ARG_COLUMNS_COUNT) or 36
        rows = barcode_format.get(zpl2.ARG_ROWS_COUNT) or 36
        return f"^BX{orientation},{height},{quality},{columns},{rows},1,_,1"
    return _ORIG_BARCODE_FORMAT(self, barcode_type, barcode_format)


def qr_data_field_prefix(error_correction):
    """Build the ``^FD`` switches of a QR code field.

    Only the error correction level and the data input mode are allowed before
    the data (``^FD<level>A,<data>^FS``). The printer encoder then picks the
    smallest version fitting the data and the character mode (alphanumeric for
    upper case letters and digits).
    """
    error_correction = error_correction or zpl2.ERROR_CORRECTION_STANDARD
    return f"{error_correction}{QR_DATA_INPUT_AUTOMATIC},"


def barcode_data(self, right, down, barcode_type, barcode_format, data):
    """Print the QR code as a graphic field when the data says so.

    The printer encoder always picks the QR version and the mask pattern by
    itself, so the only way to reproduce a reference code exactly is to build
    the matrix here and to send it as dots (``^GFA``).
    """
    if (
        barcode_type in (BARCODE_QR_CODE_CUSTOM, zpl2.BARCODE_QR_CODE)
        and isinstance(data, str)
        and data.startswith(IMAGE_MARKER)
    ):
        spec = json.loads(data[len(IMAGE_MARKER) :])
        _version, _mask, matrix = build_matrix(
            spec["data"], spec.get("error_level") or "L", None, spec.get("mask")
        )
        total_bytes, bytes_per_row, hex_data = build_bitmap_command(
            matrix, spec.get("module_size") or 7, spec.get("quiet_zone", 2)
        )
        command = "{origin}^GFA,{total},{total},{row},{data}{stop}".format(
            origin=self._field_origin(right, down),
            total=total_bytes,
            row=bytes_per_row,
            data=hex_data,
            stop=self._field_data_stop(),
        )
        self._write_command(command)
        return
    return _ORIG_BARCODE_DATA(self, right, down, barcode_type, barcode_format, data)


def font_data(self, right, down, field_format, data):
    if field_format.get(zpl2.ARG_IN_BLOCK):
        data = _truncate_block_text(data, field_format)
    return _ORIG_FONT_DATA(self, right, down, field_format, data)


zpl2.Zpl2._font_format = _font_format
zpl2.Zpl2._barcode_format = _barcode_format
zpl2.Zpl2.font_data = font_data
zpl2.Zpl2.barcode_data = barcode_data
