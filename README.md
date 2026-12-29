# LCEDA-Guard：嘉立创EDA 工程防呆审计与网表零回归工具

#嘉立创EDA AI生态热身赛

> **赛道一：工具生态赛道（插件 / CLI / SDK / 脚本）** | 支持 **嘉立创EDA专业版 CLI（v4.1+）** 与 **`.epro2` / `.eprj3` 离线工程归档**

**LCEDA-Guard** 是一款面向嘉立创EDA专业版的工程防呆审计、网表零回归比对与库存驱动 BOM 对账命令行工具，专为解决实际硬件改版、换芯片、原理图整理及 AI 辅助画板中“**DRC 为 0、飞线为 0，打样回来板子却断线不通**”的隐蔽痛点而生。

---

## 一、 核心痛点与项目缘起

在实际使用嘉立创EDA专业版（含 CLI 自动化与 AI 辅助设计）开发 **STM32 T12 桌面焊台（82 器件双层板）** 并完成打样、焊接、点亮闭环的过程中，我们真实踩中并提炼了以下高频工程坑：

1. **换芯片/改图掉网，被“0 飞线 + 0 DRC”漏放**：将运放从 `GS8551` 替换为 `TI OPA333` 后，符号尺寸变化导致相邻电阻 `R15.1` 意外脱网变成空网络焊盘；PCB 同步后 DRC 报 `Track vs SMD Pad (minDistance=0)`，一旦误删碰撞走线，飞线与 DRC 同时归零，最终导致打板回来热电偶测温通道悬空！
2. **原理图整理或局部改版缺乏网表回归基线**：整理图纸、移动器件或重构连线后，靠肉眼难以确认几十条网络、数百个引脚 100% 零改动。
3. **本地元器件库存与打板 BOM 脱节**：个人开发者和研发团队常维护本地 Excel 库存表，每次打板需人工逐行核对缺料。
4. **跨平台 CI 与离线审计需求**：在无头服务器/CI 环境或评审机器未安装嘉立创EDA客户端时，无法直接对 `.epro2` / `.eprj3` 工程执行自动化质量门禁。

---

## 二、 核心功能与命令一览

| 子命令 | 运行模式 | 核心能力 |
| :--- | :---: | :--- |
| `lceda-guard audit` | 实时 CLI | 全板原理图悬空引脚 + PCB 空网络焊盘审计 + `Track vs SMD Pad (minDistance=0)` 疑似掉网撞盘高危告警 + 重叠/飞线/DRC 综合体检 |
| `lceda-guard audit-file` | **纯离线** | 直接解析 `.epro2`/`.eprj3` 内 `.epru` 流，0.1 秒离线检出 **空网络焊盘 (`PCB_EMPTY_PAD`)**、**单端悬空网络 (`PCB_SINGLE_PIN_NET`)**、**大电流电源细线 (`PDN_THIN_POWER_TRACK`)**、**丝印 DFM 过小 (`DFM_SILK_TOO_SMALL`)** |
| `lceda-guard snapshot` | 实时 CLI | 导出标准化网表基线 JSON（按网络与引脚排序，作为改版黄金基线） |
| `lceda-guard diff` | 实时 / **离线** | 支持 JSON 或 `.epro2`/`.eprj3` 之间逐引脚语义比对，自动识别**纯网络重命名**，有差异返回退出码 `1` |
| `lceda-guard bom-check` | **纯离线** | 直接读取 `.epro2` 工程或 Excel/CSV BOM，对照本地 Excel 库存表智能匹配 LCSC 编号/型号/规格封装，输出 3 页采购对账 Excel 与 Markdown |
| `lceda-guard inspect-eprj3` | **纯离线** | 无需打开 GUI，快速输出 `.epro2`/`.eprj3` 工程元信息与器件/焊盘/网络/走线/过孔/铺铜统计 |

---

## 三、 架构总览

```text
                ┌──────────────────────────────────────────┐
                │          lceda-guard CLI (Python)        │
                └───┬──────────────────────────────────┬───┘
                    │                                  │
       [实时模式: JLCEDA Pro CLI Bridge]    [纯离线模式: .epro2/.epru Parser]
                    │                                  │
                    ▼                                  ▼
    ┌────────────────────────────────┐   ┌────────────────────────────────┐
    │ 1. audit     全板实时防呆体检    │   │ 1. audit-file   离线空焊盘/PDN  │
    │ 2. snapshot  导出黄金网表基线    │   │ 2. diff         离线网表零回归  │
    │ 3. diff      实时逐引脚网表Diff │   │ 3. bom-check    离线BOM库存对账 │
    │ 4. sessions  活跃客户端会话发现  │   │ 4. inspect-eprj3 工程规模剖析   │
    └────────────────────────────────┘   └────────────────────────────────┘
                    │                                  │
                    └──────────────┬───────────────────┘
                                   ▼
         统一退出码 (0=通过 / 1=检出阻断缺陷 / 2=输入或环境异常)
         输出格式: 终端 Markdown 诊断 / JSON / 3 页 Excel 采购对账表
```

---

## 四、 安装步骤

### 环境要求
- Python `>= 3.9`（纯离线功能与 3 个测试案例**无需安装或启动嘉立创EDA客户端**，Windows / Linux / macOS 均可直接复现）
- 若需使用实时模式（`audit` / `snapshot`），需安装并启动 **嘉立创EDA专业版 `v4.1+`**

### 安装命令
```bash
git clone https://github.com/xuexuewudi/lceda-guard.git
cd lceda-guard
pip install -e .
lceda-guard --version
```

---

## 五、 3 个可运行测试案例（含运行命令与预期结果）

仓库已内置全部 3 个独立离线测试案例，**无需启动嘉立创EDA** 即可在 `< 1 秒` 内完整复现。

### 一键复现全部案例与单元测试
```bash
python examples/run_all_cases.py
python -m unittest discover -s tests -p "test_*.py" -v
```
**预期结果**：全部 3 个案例断言通过，输出 `✅ ALL 3 REPRODUCIBLE TEST CASES PASSED 100% OFFLINE!`，且 `8/8` 单元测试 `OK`。

---

### 案例 1：真实打样闭环工程 — `STM32_T12_Desktop_Station`（复现并拦截 `R15.1` 掉网空焊盘）
- **输入工程**：
  - 故障注入版：`examples/cases/case1_t12_broken_r15.epro2`（复现真实打样遇到的 `R15.1` 掉网故障）
  - 修复通过版：`examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2`（82 器件、237 焊盘、37 网络）
- **运行命令**：
  ```bash
  # 1) 体检故障版（预期拦截 R15.1 空网络焊盘，返回退出码 1）
  lceda-guard audit-file examples/cases/case1_t12_broken_r15.epro2 --ignore-refs U4 --ignore-pins U2.4

  # 2) 体检修复版（预期 0 空焊盘通过，返回退出码 0）
  lceda-guard audit-file examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2 --ignore-refs U4 --ignore-pins U2.4

  # 3) 离线网表与实时 CLI 黄金基线交叉回归比对（预期 37 条网络 0 差异，返回退出码 0）
  lceda-guard diff --baseline examples/t12_baseline_netlist.json --current-file examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2

  # 4) 故障版 vs 修复版网表 Diff（预期精准报告 OP_OUT 缺失 R15.1，返回退出码 1）
  lceda-guard diff --baseline examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2 --current-file examples/cases/case1_t12_broken_r15.epro2
  ```
- **预期结果**：
  - 命令 1：输出 `❌ 发现阻断性问题 (FAIL)`，精准列出 `CRITICAL | PCB_EMPTY_PAD | R15.1`，退出码 `1`；
  - 命令 2：输出 `✅ 通过 (PASS)`，`空网络焊盘 0 处 | 单端悬空网络 0 条`，退出码 `0`；
  - 命令 3：输出 `✅ 100% 完全一致（0 差异）`，退出码 `0`；
  - 命令 4：输出 `❌ 检测到网表差异`，`OP_OUT` 缺失引脚 `R15.1`，退出码 `1`。

---

### 案例 2：电源模块 PDN、单端网络拼写错误与丝印 DFM 综合体检
- **输入工程**：`examples/cases/case2_buck_pdn_faulty.epro2`
- **运行命令**：
  ```bash
  lceda-guard audit-file examples/cases/case2_buck_pdn_faulty.epro2
  ```
- **预期结果**（退出码 `1`）：
  - `ERROR | PCB_SINGLE_PIN_NET`：精准检出单端悬空网络 `XL_FB_TYPO (R1.2)` 与 `GND (R2.2)`；
  - `WARNING | PDN_THIN_POWER_TRACK`：精准检出 `+24V` 存在 `6.0 mil` 过细电源线（低于 `15.0 mil` 阈值）；
  - `WARNING | DFM_SILK_TOO_SMALL`：精准检出可见丝印线宽 `2.5 mil` / 字高 `20 mil` 低于制程安全阈值。

---

### 案例 3：传感器前端改版 — 语义级网络重命名识别
- **输入工程**：`examples/cases/case3_sensor_afe_v1.epro2` vs `examples/cases/case3_sensor_afe_v2.epro2`
- **运行命令**：
  ```bash
  lceda-guard diff --baseline examples/cases/case3_sensor_afe_v1.epro2 --current-file examples/cases/case3_sensor_afe_v2.epro2
  ```
- **预期结果**（退出码 `1`）：
  - 不会误报为“删掉一条旧网 + 新建一条不相关新网”，而是自动比对引脚集合后输出：
    `疑似网络重命名（引脚集合完全一致）：AMP_OUT → ADC_SENSE（2 脚）`。

---

## 六、 异常处理与现有限制

### 规范化退出码与异常处理
| 退出码 | 含义 | 典型触发场景 |
| :---: | :--- | :--- |
| **`0`** | 审计通过 / 网表 100% 一致 | 无阻断性缺陷，可安全同步或打样 |
| **`1`** | 检出阻断性硬件缺陷或网表差异 | 空网络焊盘、单端网络、DRC 失败、网表缺脚/改名（可直接用于 CI 卡点） |
| **`2`** | 输入参数、文件或客户端环境异常 | 文件不存在、损坏的非 ZIP `.epro2` 文件、未找到 `lceda-pro.exe`、嘉立创EDA未启动（输出明确中文提示，不抛未捕获崩溃栈） |

异常处理快速验证命令：
```bash
lceda-guard audit-file not_found.epro2   # 预期输出中文报错提示，退出码 2
```

### 当前版本功能完成情况与现有限制
- **已完成**：CLI 跨进程桥接层（M1）、实时全板防呆审计（M2）、网表基线与语义 Diff（M3）、库存驱动 BOM 对账并支持 `.epro2` 直读（M4）、纯离线 `.epro2/.epru` 深度解析与体检（M5）、3 个可复现测试案例与 GitHub Actions CI（M6 代码侧）。
- **现有限制**：
  1. 实时模式（`audit` / `snapshot`）依赖本地已启动的嘉立创EDA专业版 `v4.1+` 客户端；离线模式（`audit-file` / `inspect-eprj3` / 离线 `diff` / 离线 `bom-check`）无此限制。
  2. 离线 `.epro2` 审计目前解析的是 PCB 层 `PAD_NET`、`LINE`、`ATTR`、`STRING` 记录流，尚未内置离线几何空间级 DRC（如铜皮间距/焊盘重叠仍需配合实时 `audit` 调用嘉立创原生 DRC 引擎）。
  3. 库存对账在缺少立创编号（`Cxxxxx`）时使用型号/阻容值/封装启发式匹配，对自定义非标中文命名物料建议人工复核。

---

## 七、 目标验收表与演示脚本

- 目标验收表：[ACCEPTANCE.md](./ACCEPTANCE.md)
- 演示视频分镜脚本：[docs/DEMO_SCRIPT.md](./docs/DEMO_SCRIPT.md)

---

## 八、 开源协议

MIT License

#嘉立创EDA AI生态热身赛
