# Copyright (C) 2026 metaodoo.com
# License OPL-1 (https://www.odoo.com/documentation/17.0/legal/licenses.html).

import logging
import math
from collections import defaultdict

from odoo import _, models
from odoo.exceptions import UserError

from odoo.addons.web.controllers.utils import clean_action

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_zpl_printer(self, label=False):
        """Resolve the printer for ZPL label printing.

        Priority:
            1. Per-user per-label printer (printing.label.zpl2.user.action)
            2. Label template default printer (printing.label.zpl2.default_printer_id)
            3. User's default label printer (res.users.default_label_printer_id)

        Raises UserError if no printer is configured or the resolved printer
        is not available.
        """
        self.ensure_one()
        user = self.env.user
        printer = False

        # Priority 1: user-label specific printer
        if label:
            user_action = self.env["printing.label.zpl2.user.action"].search(
                [
                    ("label_id", "=", label.id),
                    ("user_id", "=", user.id),
                    ("active", "=", True),
                ],
                limit=1,
            )
            if user_action.printer_id:
                printer = user_action.printer_id

        # Priority 2: label template default printer
        if not printer and label and label.default_printer_id:
            printer = label.default_printer_id

        # Priority 3: user default label printer
        if not printer:
            printer = user.default_label_printer_id

        if not printer:
            raise UserError(
                _(
                    "Default label printer is not configured.\n"
                    "Please set it in Preferences → Default Label Printer before continuing."
                )
            )
        if printer.status != "available":
            status_label = dict(
                printer._fields["status"]._description_selection(self.env)
            ).get(printer.status, printer.status)
            raise UserError(
                _(
                    "Default label printer '%(printer)s' is not available (status: %(status)s).\n"
                    "Please check the printer connection or change the default printer.",
                    printer=printer.name,
                    status=status_label,
                )
            )
        return printer

    def _zpl_lot_qty_by_lot(self, move_lines):
        """Return {lot_id: handled quantity} for the given move lines.

        Mirrors Odoo's "One per unit" convention for the lot quantity: lines
        whose UoM shares the reference of the unit UoM contribute their
        ``quantity``, other UoMs count as one.
        """
        uom_unit = self.env.ref("uom.product_uom_unit")
        qty_by_lot = defaultdict(float)
        for move_line in move_lines:
            if not move_line.lot_id:
                continue
            if move_line.product_uom_id.category_id == uom_unit.category_id:
                qty_by_lot[move_line.lot_id.id] += move_line.quantity
            else:
                qty_by_lot[move_line.lot_id.id] += 1
        return qty_by_lot

    def _resolve_lot_label(self, lot, picking_type):
        """Resolve the ZPL label template and copies for a given lot.

        Template priority:
            1. product.picking_lot_zpl_label_id
            2. picking_type.lot_zpl2_label_id
            3. False (use standard QWeb flow)

        Copies priority:
            1. product.picking_lot_zpl_copies (if > 0)
            2. picking_type.lot_zpl2_copies (if > 0)
            3. 1
        """
        product = lot.product_id.product_tmpl_id
        # Skip products marked as "no print picking lot label"
        if product.picking_lot_zpl_no_print:
            return False, 0
        label = product.picking_lot_zpl_label_id or picking_type.lot_zpl2_label_id
        copies = 1
        if product.picking_lot_zpl_copies and product.picking_lot_zpl_copies > 0:
            copies = product.picking_lot_zpl_copies
        elif picking_type.lot_zpl2_copies and picking_type.lot_zpl2_copies > 0:
            copies = picking_type.lot_zpl2_copies
        return label, copies

    def _resolve_product_zpl_label(self, move):
        """Resolve the ZPL label template and copies for a stock move's product.

        Template priority:
            1. product.picking_product_zpl_label_id
            2. picking_type.product_zpl2_label_id

        Copies priority:
            1. product.picking_product_zpl_copies
            2. picking_type.product_zpl2_copies
            3. 1

        Returns (label, copies). label is False if no ZPL label configured.
        """
        product = move.product_id.product_tmpl_id
        # Skip products marked as "no print picking product label"
        if product.picking_product_zpl_no_print:
            return False, 0

        pt = move.picking_id.picking_type_id
        label = product.picking_product_zpl_label_id or pt.product_zpl2_label_id
        if not label:
            return False, 0

        copies = 1
        if product.picking_product_zpl_copies and product.picking_product_zpl_copies > 0:
            copies = product.picking_product_zpl_copies
        elif pt.product_zpl2_copies and pt.product_zpl2_copies > 0:
            copies = pt.product_zpl2_copies
        return label, copies

    def _resolve_delivery_slip_zpl_label(self):
        """Resolve the ZPL label for the delivery slip of this picking.

        The delivery slip is a document (one per picking). We resolve on the
        first move's product: a product-level label takes priority over the
        picking type's default.

        Returns (label, copies). label is False if no ZPL label configured
        or the product is marked "no print delivery slip".
        """
        self.ensure_one()
        pt = self.picking_type_id
        product = self.move_ids[:1].product_id.product_tmpl_id if self.move_ids else False
        # Skip when the product is marked "no print picking delivery slip"
        if product and product.picking_delivery_slip_zpl_no_print:
            return False, 0
        product_label = product and product.picking_delivery_slip_zpl_label_id
        product_copies = product and product.picking_delivery_slip_zpl_copies or 0
        label = product_label or pt.delivery_slip_zpl2_label_id
        if not label:
            return False, 0
        copies = 1
        if product_copies and product_copies > 0:
            copies = product_copies
        elif pt.delivery_slip_zpl2_copies and pt.delivery_slip_zpl2_copies > 0:
            copies = pt.delivery_slip_zpl2_copies
        return label, copies

    def _resolve_return_slip_zpl_label(self):
        """Resolve the ZPL label for the return slip of this picking.

        Returns (label, copies). label is False if no ZPL label configured
        or the product is marked "no print return slip".
        """
        self.ensure_one()
        pt = self.picking_type_id
        product = self.move_ids[:1].product_id.product_tmpl_id if self.move_ids else False
        # Skip when the product is marked "no print picking return slip"
        if product and product.picking_return_slip_zpl_no_print:
            return False, 0
        product_label = product and product.picking_return_slip_zpl_label_id
        product_copies = product and product.picking_return_slip_zpl_copies or 0
        label = product_label or pt.return_slip_zpl2_label_id
        if not label:
            return False, 0
        copies = 1
        if product_copies and product_copies > 0:
            copies = product_copies
        elif pt.return_slip_zpl2_copies and pt.return_slip_zpl2_copies > 0:
            copies = pt.return_slip_zpl2_copies
        return label, copies

    def _get_zpl_record_for_move(self, move, label):
        """Return the record(s) to pass to ZPL label based on label's model_id.

        Returns a recordset. For labels whose model is ``stock.lot`` this
        returns the lot(s) of the move's move lines; callers should iterate
        over the result to print one label per lot.
        """
        model_name = label.model_id.model if label.model_id else False
        if model_name == "stock.move":
            return move
        elif model_name == "product.product":
            return move.product_id
        elif model_name == "product.template":
            return move.product_id.product_tmpl_id
        elif model_name == "stock.lot":
            return move.move_line_ids.mapped("lot_id")
        # Default to move record
        return move

    def _get_autoprint_report_actions(self):
        report_actions = []

        # --- Delivery slip: split into ZPL direct-print vs native PDF ---
        pickings_to_print = self.filtered(
            lambda p: p.picking_type_id.auto_print_delivery_slip
            or any(
                t.picking_delivery_slip_zpl_label_id
                for t in p.move_ids.product_id.product_tmpl_id
            )
            or p.picking_type_id.delivery_slip_zpl2_label_id
        )
        # A picking goes ZPL when: product has a delivery slip ZPL label, OR
        # the operation type format is ZPL and has a ZPL label configured.
        custom_delivery = pickings_to_print.filtered(
            lambda p: (
                p._resolve_delivery_slip_zpl_label()[0]
                and (
                    any(
                        t.picking_delivery_slip_zpl_label_id
                        for t in p.move_ids.product_id.product_tmpl_id
                    )
                    or (
                        p.picking_type_id.delivery_slip_label_to_print == "zpl"
                        and p.picking_type_id.delivery_slip_zpl2_label_id
                    )
                )
            )
        )
        for picking in custom_delivery:
            label, copies = picking._resolve_delivery_slip_zpl_label()
            if not label:
                continue
            printer = picking._get_zpl_printer(label=label)
            try:
                zpl_content = b""
                for _ in range(int(copies)):
                    zpl_content += label._generate_zpl2_data(picking)
                _logger.info(
                    "ZPL direct print: delivery slip '%s' for picking %s (%d copies)",
                    label.name,
                    picking.name,
                    copies,
                )
                printer.print_document(
                    report=None, content=zpl_content, doc_format="raw"
                )
            except Exception:
                _logger.exception(
                    "Failed to print ZPL delivery slip %s for picking %s",
                    label.name,
                    picking.name,
                )
        standard_delivery = (
            pickings_to_print
            - custom_delivery
            # Exclude pickings whose products are marked "no print delivery slip"
            - pickings_to_print.filtered(
                lambda p: any(
                    t.picking_delivery_slip_zpl_no_print
                    for t in p.move_ids.product_id.product_tmpl_id
                )
            )
        )
        if standard_delivery:
            default_report = self.env.ref(
                "stock.action_report_delivery", raise_if_not_found=False
            )
            pickings_by_pdf_report = standard_delivery.grouped(
                lambda p: p.picking_type_id.delivery_slip_pdf_report_id.id
            )
            for report_id, pickings in pickings_by_pdf_report.items():
                report = (
                    self.env["ir.actions.report"].browse(report_id)
                    if report_id
                    else default_report
                )
                if not report:
                    continue
                action = report.report_action(pickings.ids, config=False)
                clean_action(action, self.env)
                report_actions.append(action)

        # --- Return slip: split into ZPL direct-print vs native PDF ---
        pickings_print_return_slip = self.filtered(
            lambda p: p.picking_type_id.auto_print_return_slip
            or any(
                t.picking_return_slip_zpl_label_id
                for t in p.move_ids.product_id.product_tmpl_id
            )
            or p.picking_type_id.return_slip_zpl2_label_id
        )
        custom_return = pickings_print_return_slip.filtered(
            lambda p: (
                p._resolve_return_slip_zpl_label()[0]
                and (
                    any(
                        t.picking_return_slip_zpl_label_id
                        for t in p.move_ids.product_id.product_tmpl_id
                    )
                    or (
                        p.picking_type_id.return_slip_label_to_print == "zpl"
                        and p.picking_type_id.return_slip_zpl2_label_id
                    )
                )
            )
        )
        for picking in custom_return:
            label, copies = picking._resolve_return_slip_zpl_label()
            if not label:
                continue
            printer = picking._get_zpl_printer(label=label)
            try:
                zpl_content = b""
                for _ in range(int(copies)):
                    zpl_content += label._generate_zpl2_data(picking)
                _logger.info(
                    "ZPL direct print: return slip '%s' for picking %s (%d copies)",
                    label.name,
                    picking.name,
                    copies,
                )
                printer.print_document(
                    report=None, content=zpl_content, doc_format="raw"
                )
            except Exception:
                _logger.exception(
                    "Failed to print ZPL return slip %s for picking %s",
                    label.name,
                    picking.name,
                )
        standard_return = (
            pickings_print_return_slip
            - custom_return
            # Exclude pickings whose products are marked "no print return slip"
            - pickings_print_return_slip.filtered(
                lambda p: any(
                    t.picking_return_slip_zpl_no_print
                    for t in p.move_ids.product_id.product_tmpl_id
                )
            )
        )
        if standard_return:
            default_report = self.env.ref(
                "stock.return_label_report", raise_if_not_found=False
            )
            pickings_by_pdf_report = standard_return.grouped(
                lambda p: p.picking_type_id.return_slip_pdf_report_id.id
            )
            for report_id, pickings in pickings_by_pdf_report.items():
                report = (
                    self.env["ir.actions.report"].browse(report_id)
                    if report_id
                    else default_report
                )
                if not report:
                    continue
                action = report.report_action(pickings.ids, config=False)
                clean_action(action, self.env)
                report_actions.append(action)

        if self.env.user.has_group("stock.group_reception_report"):
            reception_reports_to_print = self.filtered(
                lambda p: p.picking_type_id.auto_print_reception_report
                and p.picking_type_id.code != "outgoing"
                and p.move_ids.move_dest_ids
            )
            if reception_reports_to_print:
                action = (
                    self.env.ref("stock.stock_reception_report_action")
                    .report_action(reception_reports_to_print, config=False)
                )
                clean_action(action, self.env)
                report_actions.append(action)
            reception_labels_to_print = self.filtered(
                lambda p: p.picking_type_id.auto_print_reception_report_labels
                and p.picking_type_id.code != "outgoing"
            )
            if reception_labels_to_print:
                moves_to_print = reception_labels_to_print.move_ids.move_dest_ids
                if moves_to_print:
                    quantities = ",".join(
                        str(qty)
                        for qty in moves_to_print.mapped(
                            lambda m: math.ceil(m.product_uom_qty)
                        )
                    )
                    data = {
                        "docids": moves_to_print.ids,
                        "quantity": quantities,
                    }
                    action = self.env.ref("stock.label_picking").report_action(
                        moves_to_print, data=data, config=False
                    )
                    clean_action(action, self.env)
                    report_actions.append(action)
        # Product-level override: a product with both a picking product ZPL
        # template and copies > 0 is always printed, even when the operation
        # type's auto-print switch is off (unless marked "no print", which is
        # handled inside _resolve_product_zpl_label).
        pickings_print_product_label = self.filtered(
            lambda p: p.picking_type_id.auto_print_product_labels
            or any(
                t.picking_product_zpl_label_id and t.picking_product_zpl_copies > 0
                for t in p.move_ids.product_id.product_tmpl_id
            )
        )
        # Separate pickings that use a custom ZPL II product label
        custom_pickings = pickings_print_product_label.filtered(
            lambda p: any(
                self._resolve_product_zpl_label(move)[0] for move in p.move_ids
            )
        )
        standard_pickings = pickings_print_product_label - custom_pickings

        # Custom ZPL II direct printing for product labels
        if custom_pickings:
            for picking in custom_pickings:
                for move in picking.move_ids:
                    label, copies = self._resolve_product_zpl_label(move)
                    if not label:
                        continue
                    printer = picking._get_zpl_printer(label=label)
                    records = self._get_zpl_record_for_move(move, label)
                    zpl_content = b""
                    for record in records:
                        for _ in range(int(copies)):
                            zpl_content += label._generate_zpl2_data(record)
                    _logger.info(
                        "ZPL direct print: product label '%s' for move %s (%d copies)",
                        label.name,
                        move.reference or move.id,
                        copies,
                    )
                    printer.print_document(
                        report=None, content=zpl_content, doc_format="raw"
                    )

        # Standard product label printing via product.label.layout wizard
        pickings_by_print_formats = standard_pickings.grouped(
            lambda p: p.picking_type_id.product_label_format
        )
        for print_format in standard_pickings.picking_type_id.mapped(
            "product_label_format"
        ):
            pickings = pickings_by_print_formats.get(print_format)
            wizard = self.env["product.label.layout"].create(
                {
                    "product_ids": pickings.move_ids.product_id.ids,
                    "move_ids": pickings.move_ids.ids,
                    "move_quantity": "move",
                    "print_format": pickings.picking_type_id.product_label_format,
                }
            )
            action = wizard.process()
            if action:
                clean_action(action, self.env)
                report_actions.append(action)
        if self.env.user.has_group("stock.group_production_lot"):
            # Product-level override: lots whose product has both a picking
            # lot ZPL template and copies > 0 are always printed, even when
            # the operation type's auto-print switch is off.
            pickings_print_lot_label = self.filtered(
                lambda p: (
                    p.picking_type_id.auto_print_lot_labels
                    or any(
                        t.picking_lot_zpl_label_id and t.picking_lot_zpl_copies > 0
                        for t in p.move_line_ids.lot_id.product_id.product_tmpl_id
                    )
                )
                and p.move_line_ids.lot_id
            )
            # Separate pickings that use a custom ZPL II label
            custom_pickings = pickings_print_lot_label.filtered(
                lambda p: p.picking_type_id.lot_zpl2_label_id
                or any(
                    ml.lot_id.product_id.product_tmpl_id.picking_lot_zpl_label_id
                    for ml in p.move_line_ids
                    if ml.lot_id
                )
            )
            standard_pickings = pickings_print_lot_label - custom_pickings

            # Print custom ZPL II labels directly to the printer
            for picking in custom_pickings:
                picking_type = picking.picking_type_id
                qty_by_lot = picking._zpl_lot_qty_by_lot(picking.move_line_ids)
                for lot in picking.move_line_ids.lot_id:
                    label, copies = self._resolve_lot_label(lot, picking_type)
                    if not label:
                        continue
                    # One label per handled unit: copies x lot quantity,
                    # rounded up. A zero quantity is not printed.
                    count = int(copies) * math.ceil(qty_by_lot.get(lot.id, 0))
                    if count <= 0:
                        continue
                    printer = picking._get_zpl_printer(label=label)
                    try:
                        # Batch-generate ZPL content for all copies
                        zpl_content = b""
                        for _ in range(count):
                            zpl_content += label._generate_zpl2_data(lot)
                        printer.print_document(
                            report=None,
                            content=zpl_content,
                            doc_format="raw",
                        )
                    except Exception:
                        _logger.exception(
                            "Failed to print ZPL lot label %s for lot %s",
                            label.name,
                            lot.name,
                        )

            # Standard lot label flow (built-in ZPL / PDF templates)
            pickings_by_print_formats = standard_pickings.grouped(
                lambda p: p.picking_type_id.lot_label_format
            )
            for print_format in standard_pickings.picking_type_id.mapped(
                "lot_label_format"
            ):
                pickings = pickings_by_print_formats.get(print_format)
                # Filter out move lines whose product is marked as picking lot "no print"
                move_lines = pickings.move_line_ids.filtered(
                    lambda ml: not ml.product_id.product_tmpl_id.picking_lot_zpl_no_print
                )
                if not move_lines:
                    continue
                wizard = self.env["lot.label.layout"].create(
                    {
                        "move_line_ids": move_lines.ids,
                        "label_quantity": "lots"
                        if "_lots" in print_format
                        else "units",
                        "print_format": "4x12" if "4x12" in print_format else "zpl",
                    }
                )
                action = wizard.process()
                if action:
                    clean_action(action, self.env)
                    report_actions.append(action)
        if self.env.user.has_group("stock.group_tracking_lot"):
            pickings_print_packages = self.filtered(
                lambda p: p.picking_type_id.auto_print_packages
                and p.move_line_ids.result_package_id
            )
            if pickings_print_packages:
                action = (
                    self.env.ref("stock.action_report_picking_packages")
                    .report_action(pickings_print_packages.ids, config=False)
                )
                clean_action(action, self.env)
                report_actions.append(action)
        return report_actions

    def _post_put_in_pack_hook(self, package):
        """Print a custom ZPL package label when one is configured.

        In 17.0 this hook lives on ``stock.picking`` (19.0 moved it to
        ``stock.move.line``). ``package`` is a ``stock.quant.package`` record.
        """
        self.ensure_one()
        picking_type = self.picking_type_id
        if (
            package
            and picking_type.auto_print_package_label
            and picking_type.package_zpl2_label_id
        ):
            label = picking_type.package_zpl2_label_id
            printer = self._get_zpl_printer(label=label)
            copies = picking_type.package_zpl2_copies or 1
            try:
                zpl_content = b""
                for _ in range(int(copies)):
                    zpl_content += label._generate_zpl2_data(package)
                printer.print_document(
                    report=None,
                    content=zpl_content,
                    doc_format="raw",
                )
            except Exception:
                _logger.exception(
                    "Failed to print ZPL package label %s for package %s",
                    label.name,
                    package.name,
                )
            return package
        return super()._post_put_in_pack_hook(package)
