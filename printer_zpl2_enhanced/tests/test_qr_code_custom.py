# -*- coding: utf-8 -*-
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

# Digest of the reference code (version 1, error correction L, alphanumeric,
# mask 3) of 360008P2702700001, taken from the customer label.
CUSTOMER_DIGEST = (
    "479cde8c7399010d261663ce332dd13bd2f2d76cbbec653ac2b8892aa2217433"
)


@tagged('post_install', '-at_install')
class TestQrCodeCustom(TransactionCase):
    """QR Code (Custom) 的 ZPL 数据字段与矩阵校验。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lot_model = cls.env['ir.model']._get('stock.lot')
        cls.product = cls.env['product.product'].create({
            'name': 'QR ZPL Product',
            'type': 'product',
        })
        cls.lot = cls.env['stock.lot'].create({
            'name': '360008P2702700001',
            'product_id': cls.product.id,
        })
        cls.label = cls.env['printing.label.zpl2'].create({
            'name': 'QR Label',
            'model_id': cls.lot_model.id,
            'record_id': cls.lot.id,
        })

    def _create_component(self, **values):
        vals = {
            'label_id': self.label.id,
            'name': 'QR',
            'component_type': 'qr_code_custom',
            'data': 'object.name',
            'magnification_factor': 7,
            'mask_value': 3,
            'error_correction': 'L',
            'qr_render_mode': 'native',
        }
        vals.update(values)
        return self.env['printing.label.zpl2.component'].create(vals)

    def _zpl(self):
        data = self.label._generate_zpl2_data(self.lot)
        return data.decode() if isinstance(data, bytes) else data

    def test_data_field_only_holds_documented_switches(self):
        """^FD 只能是 <纠错>A,<数据>，不能夹带版本号等自定义参数。"""
        self._create_component()
        zpl = self._zpl()
        self.assertIn('^BQN,2,7,L,3', zpl)
        self.assertIn('^FDLA,360008P2702700001^FS', zpl)
        data_field = zpl.split('^FD', 1)[1].split('^FS', 1)[0]
        self.assertEqual(data_field, 'LA,360008P2702700001')

    def test_error_correction_switch_follows_component(self):
        """^BQ 与 ^FD 的纠错等级保持一致。"""
        self._create_component(error_correction='M', mask_value=7)
        zpl = self._zpl()
        self.assertIn('^BQN,2,7,M,7', zpl)
        self.assertIn('^FDMA,360008P2702700001^FS', zpl)

    def test_model_is_always_enhanced(self):
        """模型不做配置：即使库里存着 Model 1，也按增强模型输出。"""
        self._create_component(model='1')
        self.assertIn('^BQN,2,7,L,3', self._zpl())

    def test_image_mode_prints_the_exact_matrix(self):
        """栅格化模式：不再发 ^BQ/^FD，而是把 21x21 矩阵作为 ^GFA 点阵发送。"""
        self._create_component(qr_render_mode='image', mask_value=3)
        zpl = self._zpl()
        self.assertNotIn('^BQ', zpl)
        self.assertNotIn('^FD', zpl)
        # (21 + 2 * 2 quiet zone) * 7 dots per module = 175 dots
        self.assertIn('^GFA,3850,3850,22,', zpl)
        hex_data = zpl.split('^GFA,', 1)[1].split('^FS', 1)[0].split(',', 3)[3]
        self.assertEqual(len(hex_data), 3850 * 2)

    def test_image_mode_reproduces_reference_digest(self):
        """栅格化使用的矩阵就是客户原码的矩阵。"""
        from odoo.addons.printer_zpl2_enhanced.models.qr_matrix import (
            build_matrix,
            matrix_digest,
        )

        component = self._create_component(qr_render_mode='image', mask_value=3)
        matrix = build_matrix(
            self.lot.name,
            component.error_correction,
            mask=component.mask_value,
        )[2]
        self.assertEqual(matrix_digest(matrix), CUSTOMER_DIGEST)

    def test_reference_matrix(self):
        """本地编码器复现客户原码：21x21、L 级、掩码 3。"""
        from odoo.addons.printer_zpl2_enhanced.models.qr_matrix import (
            build_matrix,
            matrix_digest,
        )

        version, mask, matrix = build_matrix('360008P2702700001', 'L', mask=3)
        self.assertEqual(version, 1)
        self.assertEqual(mask, 3)
        self.assertEqual(len(matrix), 21)
        self.assertEqual(len(matrix[0]), 21)
        self.assertEqual(matrix_digest(matrix), CUSTOMER_DIGEST)

    def test_mask_candidates_are_all_generated(self):
        """遍历掩码 0-7，尺寸相同但矩阵互不相同。"""
        from odoo.addons.printer_zpl2_enhanced.models.qr_matrix import (
            build_matrix,
            matrix_digest,
        )

        digests = set()
        for mask in range(8):
            version, _mask, matrix = build_matrix(
                '360008P2702700001', 'L', mask=mask,
            )
            self.assertEqual(version, 1)
            self.assertEqual(len(matrix), 21)
            digests.add(matrix_digest(matrix))
        self.assertEqual(len(digests), 8)

    def test_qr_debug_wizard_reports_version_and_mask(self):
        """校验向导输出编码数据、版本、纠错、掩码与 8 个候选掩码。"""
        component = self._create_component()
        action = self.label.action_qr_debug()
        self.assertEqual(action['res_model'], 'wizard.qr.debug')
        wizard = self.env['wizard.qr.debug'].with_context(
            **action['context'],
        ).create({
            'data': self.label._get_qr_component_data(self.lot, component),
            'error_level': component.error_correction,
            'mask': component.mask_value,
            'expected_version': 1,
        })
        self.assertEqual(wizard.data, '360008P2702700001')
        self.assertIn('Version: 1', wizard.info)
        self.assertIn('21 x 21', wizard.info)
        self.assertIn('Error correction: L', wizard.info)
        self.assertIn('^FDLA,360008P2702700001^FS', wizard.info)
        self.assertIn(CUSTOMER_DIGEST, wizard.info)
        self.assertTrue(wizard.matrix_image)