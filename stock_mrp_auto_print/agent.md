# AGENT 指南 — stock_mrp_auto_print（Odoo 17 库存/生产完成自动打印）

> 面向后续 AI / 维护者。修改本模块前先读本文件，并留意 §4 的双通道打印机制 与 §7 的已知坑。

---

## 1. 模块做什么

给 `stock.picking`（拣货/转移）与 `mrp.production`（生产订单）在**确认/完成时**自动打印多类文档，无需人工点击：

**生产侧（`mrp.production` MO 完成时）**
1. **生产订单**（PDF 原生报表 或 ZPL II 自定义标签直推；17.0.1.1.0 起 PDF 可选 `ir.actions.report`）
2. **产品标签**（PDF / 原生 ZPL / 自定义 ZPL 直推）
3. **完成批次/SN 标签**（PDF / 原生 ZPL / 自定义 ZPL 直推；需 `stock.group_production_lot`）
4. **新批次/SN 标签创建时打印**（自定义 ZPL 直推，17.0.1.1.0 新增）

**拣货侧（`stock.picking` 转移确认时）**
5. **交货条**（PDF 原生报表 或 ZPL II 自定义标签直推；17.0.1.1.0 起 PDF 可选 `ir.actions.report`）
6. **回执单**（同上）
7. **产品标签**（`product.label.layout` 向导 / 自定义 ZPL 直推）
8. **批次/SN 标签**（`lot.label.layout` 向导 / 自定义 ZPL 直推）
9. **包装标签**（原生 PDF；自定义 ZPL 直推在 `_post_put_in_pack_hook`）

- 模块名：`stock_mrp_auto_print` · 版本 `17.0.1.1.0` · 分类 `Printer` · 许可 `OPL-1`
- 作者：metaodoo.com（**非 OCA 上游模块**，本地商业插件）
- 定位：纯业务触发器；**不依赖** `printing_auto_base`，所有规则字段由本模块自管
- 底层能力：
  - `printer_zpl2` / `printer_zpl2_enhanced`：`printing.label.zpl2` 模板 + `_generate_zpl2_data()`
  - `base_report_to_label_printer`：用户默认标签打印机 `default_label_printer_id`
  - `printing.printer.print_document(doc_format="raw")`：raw ZPL 字节流推 CUPS

---

## 2. 依赖

| 类型 | 模块 / 模型 | 说明 |
|---|---|---|
| manifest 声明 | `stock` | 原生 `stock.picking` / `stock.picking.type` / `stock.lot` |
| manifest 声明 | `mrp` | 原生 `mrp.production` / MO 完成自动打印 |
| manifest 声明 | `printer_zpl2` | `printing.label.zpl2` 模板、`_generate_zpl2_data()` |
| manifest 声明 | `printer_zpl2_enhanced` | `printing.label.zpl2.user.action` 用户级打印机绑定；商品表单视图继承 |
| manifest 声明 | `base_report_to_label_printer` | `res.users.default_label_printer_id` |
| 隐含使用 | `stock.group_production_lot` | lot/SN 自动打印只对该组用户生效 |
| 隐含使用 | `stock.group_reception_report` / `stock.group_tracking_lot` | 收货报告 / 包装标签 |
| 隐含使用 | `product.label.layout` / `lot.label.layout` | Odoo 原生标签打印向导 |

> ⚠️ 本模块**不依赖** `printing_auto_base`，与 `printing.auto` 规则引擎无关。打印配置直接走 `stock.picking.type` + `product.template` 上的自定义字段。

---

## 3. 文件地图

```
stock_mrp_auto_print/
├── __manifest__.py                             # 元数据、depends、views
├── __init__.py                                 # import models
├── agent.md                                    # 本文件
├── models/
│   ├── __init__.py
│   ├── stock_picking_type.py                   # 操作类型上的开关、格式选择、ZPL/PDF 模板绑定、份数
│   ├── product_template.py                     # 商品级覆盖字段（模板+份数+不打印开关）
│   ├── mrp_production.py                       # MO 完成自动打印编排（含生产订单/产品/lot）
│   └── stock_picking.py                        # 拣货确认自动打印编排（含交货条/回执单/产品/lot/包装）
├── views/
│   ├── stock_picking_type_views.xml           # 拣货操作类型：产品/批次/包装 ZPL 字段替换原生格式下拉
│   ├── mrp_stock_picking_type_views.xml        # 生产操作类型：生产订单/产品/lot ZPL+格式选择
│   └── product_template_views.xml             # 商品表单 ZPL Labels 页签内 Stock/MRP 分组
├── i18n/
│   ├── stock_mrp_auto_print.pot
│   └── zh_CN.po
└── agent.md
```

**没有**：菜单 / act_window / security/ir.model.access.csv（继承已有模型，不需要新表）/ wizard。

---

## 4. 关键实现细节（改动前务必遵守）

### 4.1 入口

- **MO 完成**：`mrp.production._get_autoprint_done_report_actions()`（由 `mrp` 原生按钮触发）
- **拣货确认**：`stock.picking._get_autoprint_report_actions()`（由 `stock` 原生按钮触发）
- **新批次生成时**：`mrp.production._autoprint_generated_lot(lot_id)`，若解析到自定义 ZPL 模板则直推 CUPS，否则走 super()（原生流程）
- **打包后**：`stock.picking._post_put_in_pack_hook(package)`，若操作类型配了 `package_zpl2_label_id` 则直推 CUPS，否则走 super()

**关键约束**：
- 返回的是 **客户端动作** `do_multi_print`（由 `base_report_to_printer` 的 JS action manager 接管），不是普通的 `ir.actions.act_window`。
- 只打包**走浏览器的报表**；ZPL II 已在后端直推 CUPS，不进这个列表。
- 已直推 ZPL 的单据必须从浏览器打印列表里剔除，否则会重复打。

### 4.2 双通道打印机制（核心）

每类文档的执行顺序（以生产订单为例，交货条/回执单同构）：

```
① 过滤 eligible：操作类型开关开 OR 商品级有自定义 ZPL 模板+copies>0
② 拆两路：
   · custom_zpl：商品级 OR 操作类型级解析到 ZPL 模板 → 逐单调 _resolve_*_zpl_label() →
                 _get_zpl_printer() → 拼 N 份 raw ZPL → printer.print_document(doc_format="raw")
   · standard_pdf：剩下的 → 取"配置的 PDF 报表"（默认原生，可被操作类型覆盖）
                 → report_action() → clean_action() → 进 do_multi_print
```

### 4.3 模板解析（`_resolve_*_zpl_label`）

```python
# 模板：商品专用 > 操作类型默认
label = product_template[scenario_zpl_label_id] or picking_type[scenario_zpl_label_id]
# 份数：商品专用 (>0) > 操作类型默认 > 1
product_copies = product_template[scenario_zpl_copies]
copies = product_copies if product_copies > 0 else picking_type[scenario_zpl_copies] or 1
```

**优先级约定**：商品模板字段为 0 / 空 = "继承操作类型"，**不是"禁用"**。要禁用某商品的自动打印，必须在商品级勾选 `*_zpl_no_print` 布尔，或在操作类型层把对应开关取消。

### 4.4 渲染记录映射（`_get_zpl_record_for_label` / `_get_zpl_record_for_move`）

ZPL II 模板的 `model_id.model` 决定渲染时传哪条记录：

| 模板绑定模型 | 传入的记录（MO 场景） | 传入的记录（拣货场景） |
|---|---|---|
| `mrp.production` | 当前 MO | — |
| `stock.picking` | — | 当前 picking |
| `product.product` | `production.product_id` | `move.product_id` |
| `product.template` | `product_id.product_tmpl_id` | `product_id.product_tmpl_id` |
| `stock.lot` | `production.finished_move_line_ids.lot_id` | `move.move_line_ids.lot_id` |
| `stock.move` | — | 当前 move |
| `stock.quant.package` | — | 当前 package |

不在上表的模型直接回退到默认记录（MO / picking / move）。

### 4.5 打印机解析（`_get_zpl_printer`）

三级 fallback：

```
① printing.label.zpl2.user.action  (user+label 绑定, active=True)
② printing.label.zpl2.default_printer_id  (模板自带默认)
③ env.user.default_label_printer_id  (用户个人偏好)
```

**兜底校验**：
- 三级都拿不到打印机 → 抛 `UserError`，明确提示去哪配。
- 拿到的 `printer.status != "available"` → 抛 `UserError`，把状态翻译成可读值。

> ⚠️ 本模块**不在自己的模型上配打印机**。要改打印机，要么改 ZPL 模板默认打印机，要么改用户偏好的 `default_label_printer_id`，要么建 `printing.label.zpl2.user.action`。

### 4.6 ZPL 字节流拼接

```python
zpl_content = b"".join(label._generate_zpl2_data(record) for _copy in range(count))
printer.print_document(report=None, content=zpl_content, doc_format="raw")
```

- **N 份在一次 raw 字节流里拼好**，一次性发送，避免多次握手。
- `doc_format="raw"` 是 ZPL 打印机的关键，不能改成 PDF。

### 4.7 标签份数按数量放大

批次/SN 标签：`count = copies × ceil(qty_by_lot[lot])`（已生产数量）。
MO 生成新批次时：`count = copies × ceil(self.qty_producing)`。
生产订单 / 交货条 / 回执单 / 包装标签：**不乘数量**，只按配置份数打。

### 4.8 配置字段一览（两层）

**`stock.picking.type`（操作类型）**：

| 字段 | 类型 | 作用 |
|---|---|---|
| `auto_print_done_production_order` | Boolean | MO 完成时打印生产订单 |
| `production_order_label_to_print` | Selection(pdf/zpl) | 生产订单走 PDF 还是 ZPL |
| `production_order_pdf_report_id` | M2O `ir.actions.report` | PDF 模式下选择要打印的报表（domain 模型 = mrp.production；空 = 原生生产订单报表） |
| `production_order_zpl2_label_id` | M2O `printing.label.zpl2` | 默认生产订单 ZPL 模板（模型 = mrp.production） |
| `production_order_zpl2_copies` | Integer 0–10 | 默认份数（0 = 默认 1） |
| `product_zpl2_label_id` | M2O | 默认产品 ZPL 模板 |
| `product_zpl2_copies` | Integer 0–10 | 默认份数 |
| `done_mrp_lot_zpl2_label_id` | M2O | MO 完成时 lot ZPL 模板 |
| `done_mrp_lot_zpl2_copies` | Integer 0–10 | 份数 |
| `generated_mrp_lot_zpl2_label_id` | M2O | 创建新批次时 lot ZPL 模板 |
| `generated_mrp_lot_zpl2_copies` | Integer 0–10 | 份数 |
| `auto_print_delivery_slip` | Boolean | 原生开关：确认时打印交货条 |
| `delivery_slip_label_to_print` | Selection(pdf/zpl) | 交货条走 PDF 还是 ZPL（17.0.1.1.0 新增） |
| `delivery_slip_pdf_report_id` | M2O `ir.actions.report` | PDF 模式下选择要打印的报表（domain 模型 = stock.picking；空 = 原生交货条） |
| `delivery_slip_zpl2_label_id` | M2O | 默认交货条 ZPL 模板（模型 = stock.picking） |
| `delivery_slip_zpl2_copies` | Integer 0–10 | 份数 |
| `auto_print_return_slip` | Boolean | 原生开关：确认时打印回执单 |
| `return_slip_label_to_print` | Selection(pdf/zpl) | 回执单走 PDF 还是 ZPL（17.0.1.1.0 新增） |
| `return_slip_pdf_report_id` | M2O `ir.actions.report` | PDF 模式下选择要打印的报表（空 = 原生回执单） |
| `return_slip_zpl2_label_id` | M2O | 默认回执单 ZPL 模板（模型 = stock.picking） |
| `return_slip_zpl2_copies` | Integer 0–10 | 份数 |
| `lot_zpl2_label_id` / `lot_zpl2_copies` | — | 拣货时 lot ZPL |
| `package_zpl2_label_id` / `package_zpl2_copies` | — | 包装 ZPL |

**`product.template`（商品级覆盖）**：

| 字段 | 类型 | 作用 |
|---|---|---|
| `zpl_label_template_id` / `zpl_copies_per_label` | M2O / Int | 商品通用 ZPL 模板（产品标签 + 拣货 lot） |
| `zpl_created_lot_label_id` / `zpl_created_lot_copies` | — | 创建新批次时 lot 模板 |
| `zpl_done_lot_label_id` / `zpl_done_lot_copies` | — | MO 完成时 lot 模板 |
| `production_order_zpl2_label_id` / `production_order_zpl2_copies` | — | 商品级生产订单 ZPL 模板 |
| `picking_product_zpl_label_id` / `picking_product_zpl_copies` | — | 拣货产品标签 |
| `picking_lot_zpl_label_id` / `picking_lot_zpl_copies` | — | 拣货 lot 标签 |
| `picking_delivery_slip_zpl_label_id` / `picking_delivery_slip_zpl_copies` | — | 商品级交货条 ZPL |
| `picking_return_slip_zpl_label_id` / `picking_return_slip_zpl_copies` | — | 商品级回执单 ZPL |
| `*_zpl_no_print` / `product_zpl_no_print` / `production_order_zpl_no_print` / `picking_*_no_print` | Boolean | 各场景的"不打印"硬跳过 |

**校验**：
- 操作类型：份数必须 0–10（`@api.constrains`，0 = 默认 1）
- 商品模板：份数必须 0–6（0 = 继承操作类型）

### 4.9 视图注入点

**`mrp_stock_picking_type_views.xml`**（继承 `mrp.view_picking_type_form_inherit_mrp`）：
- 生产订单：原生 checkbox 单独一行 → 改为 `label + o_row(checkbox + 格式下拉) + 条件行(ZPL 模板/份数) + 条件行(PDF 报表选择器)`
- 产品标签 / 完成批次 / 新批次：REPLACE 原生 o_row，改为 `checkbox + ZPL 模板 + 份数`

**`stock_picking_type_views.xml`**（继承 `stock.view_picking_type_form`）：
- 产品 / 批次 / 包装：隐藏原生 `product_label_format` / `lot_label_format` / `package_label_to_print` 下拉，after 注入 ZPL 字段
- 交货条 / 回执单：原生 `auto_print_delivery_slip` / `auto_print_return_slip` checkbox 之后注入格式下拉 + PDF 报表选择器 + ZPL 模板/份数

**`product_template_views.xml`**：
- 继承 `printer_zpl2_enhanced.view_product_template_form_zpl2_labels`
- 在 `//page[@name='zpl_labels']` 内追加 Stock/MRP 分组

---

## 5. 与兄弟模块的边界

| 模块 | 关系 |
|---|---|
| `repair_auto_print` | 兄弟模块（维修单），结构相似但业务模型不同；不要顺手重构那边 |
| `printing_auto_base` | **无关**。本模块不走 `printing.auto` 规则引擎 |
| `printer_zpl2_enhanced` | 提供商品表单 ZPL Labels 页签 + 用户级打印机绑定 |
| `base_report_to_label_printer` | 提供 `default_label_printer_id` 用户偏好字段 |

---

## 6. 安装 / 升级

```bash
cd /run/media/max/DATA1/projects/odoo-dev/17.0

# 首次安装
unset PYTHONPATH BASH_ENV NODE_OPTIONS PYTHONDONTWRITEBYTECODE
venv/bin/python src/odoo/odoo-bin -c config/odoo.conf -d ot_17.0_111366 \
  -i stock_mrp_auto_print --stop-after-init --http-port=0 --gevent-port=0 --log-level=info

# 改代码后升级
venv/bin/python src/odoo/odoo-bin -c config/odoo.conf -d ot_17.0_111366 \
  -u stock_mrp_auto_print --stop-after-init --http-port=0 --gevent-port=0 --log-level=info
```

---

## 7. 已知问题 / 维护注意

- **ZPL 模板不在"报表列表"里**：它是 `printing.label.zpl2` 对象，靠 `stock.picking.type` / `product.template` 上的 M2O 字段绑定，不是 `ir.actions.report`。新增模板后必须去操作类型（或商品）表单选它，否则本模块不会发现。
- **PDF 报表选择器为空时回退原生**：`production_order_pdf_report_id` / `delivery_slip_pdf_report_id` / `return_slip_pdf_report_id` 为空时，分别回退 `mrp.action_report_production_order` / `stock.action_report_delivery` / `stock.return_label_report`。不要把空理解成"不打印"。
- **打印机不在本模块配置**：走 `printing.label.zpl2.user.action` → `default_printer_id` → `user.default_label_printer_id` 三级。排查"没打到预期打印机"时按这个顺序查。
- **商品级 `copies=0` 不是"禁用"**：是"继承操作类型"语义。要禁用某商品必须勾选对应 `*_no_print`。
- **浏览器端 report_actions 必须剔除已直推的单据**：`custom_*` recordset 是防重复打的关键，重构时不能丢。
- **`do_multi_print` 客户端动作**：前端依赖 `base_report_to_printer` 的 JS action manager；如果那个模块的 JS 没加载，前端点击完成会无反应。这不是本模块 bug。
- **`UserError` 是硬阻断**：本模块所有错误（无打印机、打印机离线、模板模型不支持）都直接抛 `UserError`，会让"确认转移"/"完成 MO"按钮失败。ZPL 直推内部异常已被 `try/except` 吞掉并 `_logger.exception`，不会阻断业务流程；但打印机解析失败仍是硬阻断。
- **OPL-1 许可**：与 OCA AGPL 模块混用前注意许可兼容。
- **Odoo 17 语法**：不要用 v18+ 的 `<list>`、`aggregator=`、SQL 类；字符串翻译用 `_()`。
- **`addons_path` 已配置**：`17.0/config/odoo.conf` 已含 `addons/report-print-send`。

---

## 8. 手工验证路径

1. 在 ZPL 模板设计器里建模板（绑定对应模型：`mrp.production` / `stock.picking` / `stock.lot` / `product.product`）。
2. 给当前用户设置 `default_label_printer_id`（用户偏好 → Label Printer），或给 ZPL 模板设 `default_printer_id`。
3. 进入 **Inventory → Configuration → Operations Types**：
   - **生产操作类型**：勾 `auto_print_done_production_order`，格式选 PDF → 选 `production_order_pdf_report_id`；或格式选 ZPL → 选 `production_order_zpl2_label_id` + 份数
   - **拣货/交货操作类型**：勾 `auto_print_delivery_slip` / `auto_print_return_slip`，分别选 PDF 报表或 ZPL 模板
4. 打开一张 MO / 一张 picking → 点"完成"/"确认" → 检查：
   - ZPL 标签是否直接出现在打印机（不弹窗）
   - PDF 是否弹出浏览器打印对话框（使用选中的报表）
   - 已直推 ZPL 的单据**不应**再出现在浏览器打印列表里

---

## 9. 协作约定

- 分支 `17.0`；提交信息用中文 + Conventional 前缀（如 `feat(stock_mrp_auto_print): ...`）。**未经明确要求不要提交/推送**。
- 改动保持最小、可验证；不要顺手重构兄弟的 `repair_auto_print`。
- 若改了配置字段或双通道逻辑，请同步更新本文件 §4 / §7 对应章节。
