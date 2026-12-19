# -*- coding: utf-8 -*-
import base64
import io

from PIL import Image, ImageDraw, ImageFont

from odoo import _, api, fields, models

from ..models.qr_matrix import build_bitmap_command, build_matrix, matrix_digest
from ..models.zpl2_patch import qr_data_field_prefix


class WizardQrDebug(models.TransientModel):
    """Reproduce a QR code matrix and compare the mask patterns.

    The printer chooses the QR version itself and the Labelary emulation
    ignores the mask value, so this wizard builds the matrix locally to check
    what is really encoded and to find the mask pattern of a reference code.
    """

    _name = "wizard.qr.debug"
    _description = "QR Code Verification"

    label_id = fields.Many2one(
        comodel_name="printing.label.zpl2", string="Label", readonly=True
    )
    component_id = fields.Many2one(
        comodel_name="printing.label.zpl2.component",
        string="Component",
        required=True,
        domain="[('label_id', '=', label_id)]",
        ondelete="cascade",
    )
    data = fields.Char(
        required=True,
        help="Data really encoded in the QR code, without the ZPL switches.",
    )
    error_level = fields.Selection(
        selection=[
            ("H", "Ultra-high Reliability Level"),
            ("Q", "High Reliability Level"),
            ("M", "Standard Level"),
            ("L", "High Density Level"),
        ],
        string="Error Correction",
        default="M",
        required=True,
    )
    mask = fields.Integer(
        string="Mask Value",
        default=0,
        help="Mask pattern sent to the printer with the ^BQ command (0-7).",
    )
    expected_version = fields.Integer(
        default=0,
        help="Version to compare with (1-40). Keep 0 to only show the "
        "version computed from the data.",
    )
    matrix_image = fields.Binary(readonly=True, string="Mask Candidates")
    info = fields.Text(readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        label = self.env["printing.label.zpl2"].browse(
            self.env.context.get("default_label_id") or []
        )
        component = self.env["printing.label.zpl2.component"].browse(
            self.env.context.get("default_component_id") or []
        )
        if label and component:
            values["label_id"] = label.id
            values["component_id"] = component.id
            values["error_level"] = component.error_correction or "M"
            values["mask"] = component.mask_value
            record = label._get_record()
            if record:
                values["data"] = label._get_qr_component_data(record, component)
        return values

    @api.model_create_multi
    def create(self, values_list):
        wizards = super().create(values_list)
        for wizard in wizards:
            wizard._refresh()
        return wizards

    def action_refresh(self):
        self.ensure_one()
        self._refresh()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def _refresh(self):
        self.ensure_one()
        data = (self.data or "").strip()
        if not data:
            self.write({"info": _("No data to encode."), "matrix_image": False})
            return

        version, _mask, matrix = build_matrix(
            data, self.error_level, version=self.expected_version or None
        )
        size = len(matrix)
        zpl = ""
        component = self.component_id
        if component:
            if component.qr_render_mode == "image":
                total_bytes, bytes_per_row, hex_data = build_bitmap_command(
                    matrix, component.magnification_factor or 7
                )
                zpl = "^GFA,%s,%s,%s,%s..." % (
                    total_bytes,
                    total_bytes,
                    bytes_per_row,
                    hex_data[:40],
                )
            else:
                zpl = "^BQ%s,%s,%s,%s,%s^FD%s%s^FS" % (
                    component.orientation,
                    "2",  # the custom QR code always uses the enhanced model
                    component.magnification_factor,
                    component.error_correction,
                    component.mask_value,
                    qr_data_field_prefix(component.error_correction),
                    data,
                )

        candidates = [
            build_matrix(data, self.error_level, version=version, mask=mask)[2]
            for mask in range(8)
        ]
        lines = [
            _("Encoded data: %s", data),
            _("Version: %(version)s (%(size)s x %(size)s modules)",
              version=version, size=size),
            _("Error correction: %s", self.error_level),
            _("Mask sent to the printer: %s", self.mask),
            _("Matrix digest: %s", matrix_digest(matrix)),
        ]
        if self.expected_version and version != self.expected_version:
            lines.append(
                _("Warning: the data requires version %(version)s, not %(expected)s.",
                  version=version, expected=self.expected_version)
            )
        elif component and component.qr_render_mode == "image":
            lines.append(
                _("Render mode: rasterized (^GF), the matrix above is exactly "
                  "what the printer receives.")
            )
        else:
            lines.append(_("Warning: the printer chooses the version and the "
                           "mask itself; they cannot be forced with ^BQ / ^FD."))
        if zpl:
            lines.append(_("ZPL: %s", zpl))
        lines.append(_("Mask candidates:"))
        lines.extend(
            "  M%s -> %sx%s %s"
            % (mask, len(matrix), len(matrix), matrix_digest(candidate))
            for mask, candidate in enumerate(candidates)
        )
        self.write(
            {
                "info": "\n".join(lines),
                "matrix_image": self._render_candidates(candidates),
            }
        )

    def _render_candidates(self, candidates):
        """Draw the eight mask patterns side by side as a single PNG."""
        module = 10
        margin = 12
        caption = 22
        columns = 4
        cell = len(candidates[0]) * module
        width = columns * (cell + 2 * margin)
        height = 2 * (cell + caption + 2 * margin)
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=16)
        for index, matrix in enumerate(candidates):
            left = (index % columns) * (cell + 2 * margin) + margin
            top = (index // columns) * (cell + caption + 2 * margin) + margin
            for row, line in enumerate(matrix):
                for column, value in enumerate(line):
                    if not value:
                        continue
                    x = left + column * module
                    y = top + row * module
                    draw.rectangle([x, y, x + module - 1, y + module - 1], fill="black")
            draw.text(
                (left, top + cell + 4),
                "Mask %s" % index,
                fill="black",
                font=font,
            )
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return base64.b64encode(buffer.getvalue())