# -*- coding: utf-8 -*-
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestLabelFormView(TransactionCase):
    """标签表单的继承视图只能被应用一次。"""

    def test_no_duplicated_inheritance(self):
        """重复的继承视图会让页签和字段成对出现（两个“用户打印机”）。"""
        view = self.env.ref('printer_zpl2.view_printing_label_zpl2_form')
        arch = self.env['ir.ui.view'].get_view(view.id)['arch']
        self.assertEqual(arch.count('string="User Printers"'), 1)
        self.assertEqual(arch.count('name="darkness"'), 1)
        self.assertEqual(arch.count('name="qr_render_mode"'), 1)