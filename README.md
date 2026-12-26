# LCEDA-Guard：嘉立创EDA 工程防呆审计与网表零回归工具

> `#嘉立创EDA AI生态热身赛` | **赛道一：工具生态赛道（CLI / 脚本 / 审计工具）**

**LCEDA-Guard** 是一款面向 **嘉立创EDA专业版 CLI（v4.1+）** 与 **`.eprj3` 工程文件** 的工程防呆审计与回归校验命令行工具，专为解决实际硬件改版、AI 辅助画板及自动布线流程中“**DRC 为 0、飞线为 0，打样回来板子却断线不通**”的隐蔽致命痛点而生。

---

## 一、 核心痛点与项目缘起

在实际使用嘉立创EDA专业版（含 CLI 自动化与 AI 辅助设计）开发 **STM32 T12 桌面焊台** 并完成实物打样焊接的过程中，我们真实踩中并总结了以下高频工程坑：

1. **换芯片/改图掉网，被“0 飞线 + 0 DRC”漏放**：替换封装/符号外形变化（如运放 `GS8551` 换 `TI OPA333`）时，相邻电阻引脚意外丢网变成无网络焊盘；PCB 同步后 DRC 报 `Track vs SMD Pad (minDistance=0)`，一旦误删碰撞走线，飞线与 DRC 同时归零，最终导致实物打板断线！
2. **原理图整理或局部改版缺乏网表回归基线**：整理图纸、移动器件或重构连线后，靠肉眼很难保证几十条网络、数百个引脚 100% 零改动。
3. **本地元器件库存与打板 BOM 脱节**：个人开发者和研发团队手头常有 Excel 元器件库存表，每次打板都要人工逐行比对哪些已有库存、哪些缺料需补买。
4. **Windows 下 Electron GUI CLI 捕获不便**：嘉立创EDA专业版 CLI 在 Windows PowerShell 中直接调用存在 stdout 捕获与超时痛点，缺少稳定可编程的 Python CLI 桥接封装。

---

## 二、 核心功能模块

| 子命令 | 核心能力 | 解决的工程痛点 |
| :--- | :--- | :--- |
| `lceda-guard audit` | **全板防呆体检**（原理图悬空引脚审计 + PCB 空网络焊盘审计 + `Track vs SMD Pad (minDistance=0)` 掉网高危告警 + 器件重叠/飞线/DRC 综合报告） | 杜绝换芯片掉网、空焊盘被 0 DRC 放过导致的废板 |
| `lceda-guard snapshot` | **导出工程网表基线快照**（标准化 JSON，按网络与引脚排序） | 为原理图整理、换型改版建立可追溯的黄金基线 |
| `lceda-guard diff` | **网表逐引脚语义 Diff 回归检查**（精确报告新增/缺失/改名的每一条网络与每一个引脚，非零退出码可直接接入 CI） | 保证原理图重构、AI 修改后 100% 零网表回归错误 |
| `lceda-guard bom-check` | **本地 Excel 库存驱动的 BOM 缺料对账**（对照工程实时 BOM 与本地库存表，自动按立创编号/型号/规格匹配，输出多工作表缺料采购 Excel & Markdown 报告） | 省去人工核料，避免重复下单或漏买关键器件 |
| `lceda-guard inspect-eprj3` | **离线 `.epro2` / `.eprj3` 工程元数据解析**（无需启动 EDA GUI 即可在 CI/Linux/Windows 离线解析工程结构与规模统计） | 支持无头环境与跨平台 CI 复现 |
| `lceda-guard audit-file` | **纯离线全板防呆体检**（直接解析 `.epro2` 内部 `.epru` 工程流，离线检出空网络焊盘、单端悬空网络、电源细线 PDN、丝印 DFM） | 0.1 秒离线拦截废板隐患，与实时 CLI 网表 100% 一致 |

---

## 三、 架构总览

```text
                ┌──────────────────────────────────────┐
                │         lceda-guard CLI (Python)     │
                └───┬──────────────────────────────┬───┘
                    │                              │
        [实时模式: JLCEDA Pro CLI Bridge]   [离线模式: .eprj3 Archive]
                    │                              │
                    ▼                              ▼
    ┌───────────────────────────────┐   ┌─────────────────────────┐
    │ 1. audit     全板防呆与掉网审计 │   │ inspect-eprj3 离线结构分析 │
    │ 2. snapshot  导出黄金网表基线   │   │ (支持无GUI/CI流水线复现)  │
    │ 3. diff      逐引脚网表回归比对 │   └─────────────────────────┘
    │ 4. bom-check 库存驱动BOM对账   │
    └───────────────────────────────┘
                    │
                    ▼
       输出: 终端彩色诊断 / JSON / Markdown / Excel 采购对账单
```

---

## 四、 快速安装与使用

### 环境要求
- Python `>= 3.9`
- 嘉立创EDA专业版 `v4.1+`（实时模式需开启客户端；离线 `.eprj3` 分析无需客户端）

### 安装
```bash
git clone https://github.com/xuexuewudi/lceda-guard.git
cd lceda-guard
pip install -e .
```

### 常用命令示例
```bash
# 1. 对当前打开的嘉立创EDA工程执行全板防呆体检（含悬空引脚、空网络焊盘、高危DRC）
lceda-guard audit --sch-uuid <SCH_PAGE_UUID> --pcb-uuid <PCB_UUID> --report audit_report.md

# 2. 改版/整理原理图前导出黄金网表基线
lceda-guard snapshot --sch-uuid <SCH_PAGE_UUID> --out baseline_netlist.json

# 3. 改版后执行 100% 逐引脚网表回归比对（发现任何差异返回退出码 1）
lceda-guard diff --baseline baseline_netlist.json --sch-uuid <SCH_PAGE_UUID>

# 4. 对照本地 Excel 库存表生成缺料采购清单
lceda-guard bom-check --bom project_bom.xlsx --inventory my_stock.xlsx --out bom_reconcile.xlsx

# 5. 离线解析与纯离线防呆体检（无需安装或打开嘉立创EDA客户端！）
lceda-guard inspect-eprj3 examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2
lceda-guard audit-file examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2 --ignore-refs U4 --ignore-pins U2.4

# 6. 一键复现全部 3 个独立测试案例与单元测试（< 1 秒完成）
python examples/run_all_cases.py
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 五、 测试案例规划（≥ 3 个真实可运行案例）

1. **案例 1（真实打样实焊闭环）**：`STM32_T12_Desktop_Station`（82 颗器件、37 条网络双层板）
   - 复现 `R15.1` 掉网空焊盘故障检出 → 修复后 0 漏洞通过 + 原理图 8 模块整理前后 100% 零差异回归验证 + 57 项本地库存表 BOM 自动对账。
2. **案例 2（电源模块测试工程）**：`Buck_LDO_Power_Module`（含刻意注入的单端悬空电阻、重复网络名、DRC 碰撞掉网用例）。
3. **案例 3（MCU/传感器前端测试工程）**：`Sensor_AFE_Board`（验证不同规模工程下的离线 `.eprj3` 解析、网表 Diff 与规则忽略白名单 `NC` / 未用 GPIO 过滤）。

---

## 六、 目标验收表

详见 [ACCEPTANCE.md](./ACCEPTANCE.md)。

---

## 七、 开源协议

MIT License
