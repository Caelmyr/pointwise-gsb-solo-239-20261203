# GSB-239 合成徽章 · Machine grid 角保留重采样采用说明

- 批次：`GSB-239 · Synthetic badge corner resampling`（服务 `http://127.0.0.1:20642/`，数据根 `/workspace/data`）
- 工作区 id：`5177ae610de7435db1921558c91e989e`
- 采用 Finding（Save finding）：`da4d3c64f86c429493f4a2fa2649c6b9`
- 下载：`http://127.0.0.1:20642/api/results/da4d3c64f86c429493f4a2fa2649c6b9/needle.stjson`
- 材料：`/workspace/data/needle-resampling-inputs/`（work-card.json、original.stjson、source-path.png、source-support.png）
- 性质：明示程序合成小件，非实绣实验。

## 1. 工卡给出的硬条件

| 项 | 值 |
| --- | --- |
| 原路线 A→B→C→D（mm） | (2,4) → (6,4) → (6,4.4) → (10,4.4) |
| 源格 / 比例 | 160×100 像素，0.1 mm/原像素（B=(60,40)、C=(60,44)） |
| 机台网格 | 0.1 mm，原点 (0,0) |
| 针规（实际针距） | 0.6 – 2.5 mm |
| 全程顺向同步偏离 | ≤ 0.35 mm |
| 角承诺 | B=(6,4)、C=(6,4.4)，各自针脚容差 0.05 mm |
| 行程 | 仅开头一次抬针定位到 A；其后全部连续缝，无中间 jump/trim/换线/回缝，thread=0 |
| 独立支持 | source-support.png 为 160×100 全白掩膜（全格有测，sha256 `b700b054…29e34`） |

## 2. 为什么 B、C 不能一起保

角容差 0.05 mm 恰好等于半个网格步长：在 0.1 mm 网格上，距 B 或 C 不超过 0.05 mm 的网格点只有角点本身。因此同时保 B、C 就必须在命令序列里出现针位 (6,4) 与 (6,4.4)，二者相邻（中间沿 0.4 mm 竖腿没有任何能满足针规的网格点；插入 (6,4.1/4.2/4.3) 只会产生 0.1–0.3 mm 的更短针），直连针长 0.4 mm < 最小针距 0.6 mm。绕到 C 之后再回到 C 则违反 A→D 顺向、不得回退原站的约定。规划器对 B–C 区间的网格候选图做了带针规与偏离检查的最短路搜索，确认该区间无合法链。

## 3. 实际采用针序（本文件就是下载/重开的那份）

| # | 命令 | x_mm | y_mm | 本段针长 mm | 对应原站 / 说明 |
| --- | --- | --- | --- | --- | --- |
| 0 | jump | 2.0 | 4.0 | — | A，唯一抬针定位 |
| 1 | stitch | 3.6 | 4.0 | 1.60 | A→B 轨上的重新分针点（非角） |
| 2 | stitch | 6.0 | 4.0 | 2.40 | **B 原角针脚，距离 0.000 mm，在 0.05 容差内** |
| 3 | stitch | 6.5 | 4.4 | √0.41 = 0.6403 | 网格斜桥：B → C 后出轨点；对原折线最大同步偏离 **0.3123 mm（< 0.35）**，峰值在 C |
| 4 | stitch | 8.1 | 4.4 | 1.60 | C→D 轨上重新分针点 |
| 5 | stitch | 10.0 | 4.4 | 1.90 | D（末位与工卡一致） |

- 6 条命令（1 jump + 5 stitch），全部坐标为 0.1 mm 网格整数步；针长区间 [0.6403, 2.4]，全部落在 [0.6, 2.5]。
- 除第 3 针为跨越 B–C 折角的弦外，其余针脚都在原路线上；第 3 针的弦把原子路径 B→C→(6.5,4.4) 一次跨过，C 处的几何偏离 0.3123 mm 是全链最大值。
- **保了 B**：命令 2 即 B 的真实落针（不是长线擦过），前端 Saved finding 的 `needle stations` 表可点 “View pixel” 回到原站像素 (60,40)，回读 RGB 26/66/150（针路蓝）。
- **C 怎样变了**：C=(6,4.4) 不再有落针；0.4 mm 的 B–C 短竖腿与随后 0.5 mm 横段被合并为一根从 B 到网格点 (6.5,4.4) 的合法斜针。C 相对该针弦的距离 0.312 mm，在原单 0.35 mm 偏离许可内；C 角以“被跨过的折角站”身份保留在对应关系与验收报告中（`corner_outcomes` 中 `retained=false`，最近针脚为 B，距离 0.4 mm）。
- 没有把任何其他文件的角承诺拼进本采用。

## 4. 本采用自身的七项受理（Finding 报告 `acceptance` / `validation_checks`）

`source_grid`、`machine_grid`、`endpoints_travel`、`stitch_gauge`、`order_deviation`、`original_support`、`adopted_corners` 全部 pass（7/0/0，无缺证）。Reproduce from captures 复算一致（`match=true`）。

## 5. 合作厂独立针序的比较结论（原 Independent needle-file comparison，`needle-repeat`）

比较仍先保留普通逐命令比对（`matches/different_commands/examples` 原样返回；演示工单的精确副本仍 `matches=true`，官方 `scripts/smoke.py` 全绿）。当请求带工卡参数与 `required_corner_labels=["B"]` 时，新增文件级语义受理：

| 独立文件（同批上传为第二捕获） | 结果 Finding | 语义受理 | 说明 |
| --- | --- | --- | --- |
| `partner-legal-resplit.stjson`（10 针，不同中间点/针数，同样保 B、同一斜桥） | `a54677be14214177bf12e47fcf820c68` | **接受** | 网格/针规/顺序/偏离/支持/B 角全过；普通逐命令比对 `matches=false, different_commands=9`（针数不同），但不错退 |
| 本次下载的 `adopted.stjson` 重新导入后再比较 | `911e05209ce542a38d1a48255a2d4abe` | **接受** | 下载件重开即本采用，闭环一致 |
| 原始 `original.stjson` 原样作为合作厂回件（保 B、C 但含 0.4 短腿与两段 4.0 长针） | `17072cf78b2c4a0aa3df686b8f4f9b38` | **拒收** | `stitch_gauge` 3 处违规（0.4 太短 ×1、4.0 超长 ×2）；同字节的普通逐命令比对却是 `matches=true`——直观说明两层判定各司其职，“画得像/原封不动”不能替不合针规过关 |
| `partner-deviation-bad.stjson`（B→(7,4.4) 大斜切） | `602da92f57e9478da1cbbd2719edfd2c` | **拒收** | 最大同步偏离 0.3714 mm > 0.35，`order_deviation` 失败 |
| `partner-corner-C.stjson`（合法的保 C 方案） | （仅预览，未存 Finding） | 要求 B 时拒收（`adopted_corners` 缺 B）；改用 `required_corner_labels=["C"]` 时接受 | 证明受理按本次采用选定的角集判定，不硬编码 B，也不跨文件拼承诺 |
| 工单不上传 source-support.png，再比合法分针 | 工作区 `822c7acb53d74375af15d08d59985fed` 内 Finding `1c1fc767062044f995bb50d972b6adbc` | **扣证拒收** | `original_support` = `missing_evidence`：没有独立支持掩膜时，全 valid 网格只是针文档渲染，不能当成实测原测；报告明确指出缺原测 |

canonical 工作区 `5177ae61…` 内 7 个存档 Finding（5 个验证流程 + 2 个浏览器工具轨实操 Save）在最终代码下 `Reproduce from captures` 全部 `match=true`（报告与全部平面逐字节一致）。完整机器可读结果：`verification-summary.json`（23/23 检查通过）。浏览器实测截图：`ui-01-adoption-finding.png`、`ui-02-jump-to-source-B.png`、`ui-03-legal-comparison-accepted.png`、`ui-04-short-comparison-rejected.png`、`ui-05-interactive-comparison-save.png`。

## 6. 复现入口

```bash
# 服务（本环境已在 20642 运行；等价于 README 的本地运行方式）
PYTHONPATH=/workspace:/opt/pointwise-env/site-packages \
STITCHFORGE_DATA=/workspace/data STITCHFORGE_PORT=20642 \
  python3 -m stitchforge.web

# 纯 HTTP 端到端（建批、上传、Save finding、下载、四类比较、缺证路径、Reproduce）
python3 -I /workspace/scripts/needle_resampling_verify.py

# 浏览器 UI 实测（Saved finding、View pixel 回原站、受理横幅）
python3 -I /workspace/scripts/needle_resampling_ui_check.py

# 既有普通冒烟（17 个原操作）
python3 /workspace/scripts/smoke.py http://127.0.0.1:20642
```

原生 API 调用形态（与 READ-ME 给的 machine-grid 入口同构）：

```json
POST /api/workspaces/<ws>/measure
{
  "operation": "machine-resample",
  "captures": ["<original.stjson+source-support 捕获 id>"],
  "params": { "work_card": { /* work-card.json 全文 */ } },
  "save": true
}
```

比较：

```json
POST /api/workspaces/<ws>/measure
{
  "operation": "needle-repeat",
  "captures": ["<工单捕获 id>", "<合作厂 .stjson 捕获 id>"],
  "params": { "work_card": { /* work-card.json */ }, "required_corner_labels": ["B"] },
  "save": true
}
```

新增代码：`stitchforge/resampling.py`（工卡归一化、网格候选+DP 规划、几何偏离、文件级受理）；
接线：`stitchforge/operations.py`（注册 `machine-resample`）、`stitchforge/stitch_tools.py`（handler 与 `returned` 语义受理）、`stitchforge/web.py`（下载白名单）、`static/survey.js` + `survey.css`（受理判定块、新操作下载按钮）。
