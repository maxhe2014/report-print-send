# Copyright 2026 metaodoo.com
# License OPL-1 (https://www.odoo.com/documentation/17.0/legal/licenses.html).

"""QR code matrix helpers.

They rely on ``reportlab``, already required by Odoo, so that the verification
tooling does not introduce a new dependency. The same encoder is used to
reproduce a customer QR code module by module: version, error correction level
and mask pattern can all be forced here (unlike the printer, which only accepts
the error correction level and the data input mode).
"""

import binascii
import hashlib

from reportlab.graphics.barcode.qrencoder import QRErrorCorrectLevel, QRCode

# Prefix marking a component data that must be rasterised instead of being
# handed over to the printer encoder. It starts with an ASCII control
# character so that it can never collide with real business data.
IMAGE_MARKER = "\x1fqrimage:"

ERROR_LEVELS = {
    "L": QRErrorCorrectLevel.L,
    "M": QRErrorCorrectLevel.M,
    "Q": QRErrorCorrectLevel.Q,
    "H": QRErrorCorrectLevel.H,
}


def build_matrix(data, error_level="M", version=None, mask=None):
    """Return ``(version, mask, matrix)`` for ``data``.

    ``version`` is forced when given (1-40), otherwise the smallest version
    fitting the data is kept, like the printer encoder does. ``mask`` forces
    the mask pattern (0-7); when omitted the best pattern is chosen.
    """
    qr = QRCode(version or None, ERROR_LEVELS[error_level])
    qr.addData(data)
    if qr.version is None:
        qr.version = qr.calculate_version()
    mask = qr.getBestMaskPattern() if mask is None else mask
    qr.makeImpl(False, mask)
    matrix = [[bool(value) for value in row] for row in qr.modules]
    return qr.version, mask, matrix


def matrix_digest(matrix):
    """SHA-256 digest of a matrix, to compare two codes module by module."""
    payload = "".join("1" if value else "0" for row in matrix for value in row)
    return hashlib.sha256(payload.encode()).hexdigest()


def build_bitmap_command(matrix, module_size=7, quiet_zone=2):
    """Return the ``^GFA`` payload of a matrix.

    The result is ``(total_bytes, bytes_per_row, hex_data)``. Printing the
    matrix as a graphic field is the only way to get the exact same code as
    the reference: the printer encoder picks the version and the mask itself.
    """
    size = len(matrix)
    dots = (size + 2 * quiet_zone) * module_size
    bytes_per_row = (dots + 7) // 8
    lines = []
    for y in range(dots):
        line = bytearray(bytes_per_row)
        module_y = y // module_size - quiet_zone
        if 0 <= module_y < size:
            source = matrix[module_y]
            for x in range(dots):
                module_x = x // module_size - quiet_zone
                if 0 <= module_x < size and source[module_x]:
                    line[x // 8] |= 0x80 >> (x % 8)
        lines.append(binascii.hexlify(bytes(line)).upper().decode())
    total_bytes = bytes_per_row * dots
    return total_bytes, bytes_per_row, "".join(lines)