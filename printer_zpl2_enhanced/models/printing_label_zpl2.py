# Copyright (C) 2026 metaodoo.com
# License OPL-1 (https://www.odoo.com/documentation/17.0/legal/licenses.html).

import json

from odoo import _, fields, models
from odoo.exceptions import UserError

from .qr_matrix import IMAGE_MARKER
from .zpl2_patch import (
    BARCODE_QR_CODE_CUSTOM,
    ZPL2_GENERATION_CONTEXT,
    qr_data_field_prefix,
)


class PrintingLabelZpl2(models.Model):
    """Make the 'Action' menu toggle act on a single label template.

    The base ``printer_zpl2`` implementation works at model level:

    * ``create_action`` associates every label of the same model at once;
    * ``unlink_action`` deletes the shared action, which silently detaches
      every other label of that model.

    Both are surprising when several templates exist for one model. We keep
    the standard action binding (needed for the form's "Print Label" menu
    entry) but scope the add/remove operations to the current record only.

    The model also carries the printing options that used to live in the
    upstream addon: print darkness, the label default printer and the
    per-user printer overrides.
    """

    _inherit = 'printing.label.zpl2'

    darkness = fields.Integer(
        string="Print Darkness",
        default=0,
        help="Control the print darkness from -30 (lightest) to 30 "
        "(darkest). 0 is the default value.",
    )
    default_printer_id = fields.Many2one(
        comodel_name="printing.printer",
        string="Default Printer",
        help="Default printer used for automatic printing of this label. "
        "Takes priority over the user's default label printer, but is "
        "overridden by a per-user printer configured in the User Printers "
        "list below.",
    )
    user_action_ids = fields.One2many(
        comodel_name="printing.label.zpl2.user.action",
        inverse_name="label_id",
        string="User Printers",
        help="Per-user printer overrides for this label. If a user has a "
        "record here with an active printer, that printer takes priority "
        "over the label's default printer and the user's default label "
        "printer.",
    )

    def _get_component_data(self, record, component, eval_args):
        """Expose ``env`` to the label data expressions and prepare QR data."""
        eval_args = dict(eval_args, env=record.env)
        data = super()._get_component_data(record, component, eval_args)
        if (
            component.component_type != BARCODE_QR_CODE_CUSTOM
            or not isinstance(data, str)
            or data == "component_not_show"
        ):
            return data
        if component.qr_render_mode == "image":
            # The matrix is built here, so that the version, the error
            # correction level and the mask pattern are the requested ones.
            return IMAGE_MARKER + json.dumps(
                {
                    "data": data,
                    "error_level": component.error_correction or "L",
                    "mask": component.mask_value,
                    "module_size": component.magnification_factor or 7,
                }
            )
        # Printer side encoding: only the documented error correction / data
        # input switches are allowed, anything else ends up in the data.
        return qr_data_field_prefix(component.error_correction) + data

    def _get_qr_component_data(self, record, component):
        """Return the business data of a QR component, without ZPL switches."""
        for line_component, data, _x, _y in self._get_to_data_to_print(record):
            if line_component != component or not isinstance(data, str):
                continue
            if data.startswith(IMAGE_MARKER):
                return json.loads(data[len(IMAGE_MARKER) :]).get("data", "")
            prefix = qr_data_field_prefix(component.error_correction)
            if data.startswith(prefix):
                return data[len(prefix) :]
            return data
        return ""

    def action_qr_debug(self):
        """Open the QR verification wizard on the label's QR component."""
        self.ensure_one()
        component = self.component_ids.filtered(
            lambda component: component.component_type == BARCODE_QR_CODE_CUSTOM
        )[:1]
        if not component:
            raise UserError(
                _("This label has no 'QR Code (Custom)' component to verify.")
            )
        return {
            'type': 'ir.actions.act_window',
            'name': _("QR Code Verification"),
            'res_model': 'wizard.qr.debug',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_label_id': self.id,
                'default_component_id': component.id,
            },
        }

    def _generate_zpl2_components_data(self, label_data, record, *args, **kwargs):
        """Flag the generation context read by the component overrides."""
        return super(
            PrintingLabelZpl2, self.with_context(**{ZPL2_GENERATION_CONTEXT: True})
        )._generate_zpl2_components_data(label_data, record, *args, **kwargs)

    def _generate_zpl2_data(self, record, page_count=1, **extra):
        data = super()._generate_zpl2_data(record, page_count=page_count, **extra)
        if self.darkness and not extra.get("labelary_emul"):
            # The base generator returns the ZPL stream as bytes.
            if isinstance(data, bytes):
                data = data.replace(
                    b"^XA", b"^XA^MD" + str(self.darkness).encode()
                )
            elif isinstance(data, str):
                data = data.replace("^XA", f"^XA^MD{self.darkness}")
        return data

    def create_action(self):
        """Bind only the labels explicitly requested to the model's action."""
        action_model = self.env['ir.actions.act_window']
        for label in self:
            if label.action_window_id:
                continue
            action = action_model.search([
                ('binding_model_id', '=', label.model_id.id),
                ('res_model', '=', 'wizard.print.record.label'),
                ('view_mode', '=', 'form'),
                ('binding_type', '=', 'action'),
            ], limit=1)
            if not action:
                action = self.new_action(label.model_id.id)
            label.action_window_id = action
        return True

    def unlink_action(self):
        """Detach these labels and delete the action once it is unused."""
        # The action is shared by every label of the model. Once no template is
        # bound to it anymore, it has to be removed too: otherwise the model's
        # Action menu keeps showing "Print Label" with no selectable template.
        actions = self.mapped('action_window_id')
        self.write({'action_window_id': False})
        for action in actions:
            if not self.search_count([('action_window_id', '=', action.id)]):
                action.unlink()
        return True
