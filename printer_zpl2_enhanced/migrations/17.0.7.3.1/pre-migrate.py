# Copyright 2026 metaodoo.com
# License OPL-1 (https://www.odoo.com/documentation/17.0/legal/licenses.html).

"""Delete orphan copies of the label form extension view.

Renaming the record's XML ID left the previous ``ir_ui_view`` row behind
without any XML ID. Odoo keeps applying every extension view of a model, so
each inherited block was applied twice: two "User Printers" pages and two
"Print Darkness" fields in the label form. The orphan row can only come from
this module: it is an extension of the label form carrying our own fields.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        DELETE FROM ir_ui_view view
        WHERE view.model = 'printing.label.zpl2'
          AND view.mode = 'extension'
          AND view.arch_db::text LIKE '%default_printer_id%'
          AND NOT EXISTS (
              SELECT 1
              FROM ir_model_data data
              WHERE data.model = 'ir.ui.view' AND data.res_id = view.id
          )
          AND NOT EXISTS (
              SELECT 1 FROM ir_ui_view child WHERE child.inherit_id = view.id
          )
        """
    )