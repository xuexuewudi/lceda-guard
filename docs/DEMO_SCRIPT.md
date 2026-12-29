# LCEDA-Guard 演示视频录屏脚本（2分30秒 ~ 3分钟）

> **发布标题 / 简介必带话题**：`#嘉立创EDA AI生态热身赛`
> **建议发布平台**：B站 / 抖音 / 视频号 / 开源广场（确保评审期间公开可正常观看，不要设私密或仅粉丝可见）

---

## 0:00 – 0:30 | ① 使用场景与解决的真实痛点
- **画面**：展示你实焊点亮成功的 **STM32 T12 桌面焊台** 实物图/短视频，切到嘉立创EDA工程界面。
- **口播要点**：
  > “大家好，我参赛的作品是工具生态赛道的 **LCEDA-Guard**。我在用嘉立创EDA专业版和 CLI 做这台 STM32 T12 焊台时踩了一个非常隐蔽的坑：把运放从 GS8551 换成 TI OPA333 后，相邻电阻 `R15.1` 意外脱网变成空焊盘，同步 PCB 后 DRC 报碰撞，误删那段走线后，**飞线为 0、DRC 也为 0**，结果打板回来实焊才发现热电偶测温彻底悬空。为了彻底杜绝这类‘0 飞线 0 DRC 却出废板’的问题，我开发了这款面向嘉立创EDA CLI 和 `.epro2` 工程的防呆审计与网表零回归工具。”

---

## 0:30 – 1:40 | ② 真实操作过程与 3 个测试案例运行结果
- **画面**：终端全屏（字体调大清晰可见），依次运行以下命令：
  1. **案例 1 — 拦截真实 `R15.1` 掉网故障 & 验证修复版通过**：
     ```bash
     lceda-guard audit-file examples/cases/case1_t12_broken_r15.epro2 --ignore-refs U4 --ignore-pins U2.4
     echo $LASTEXITCODE   # 展示返回退出码 1（CI 可直接拦住）
     lceda-guard diff --baseline examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2 --current-file examples/cases/case1_t12_broken_r15.epro2
     lceda-guard audit-file examples/ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2 --ignore-refs U4 --ignore-pins U2.4
     ```
     *解说*：“不用打开嘉立创客户端，0.1 秒直接离线解析 `.epro2` 工程，立刻抓出 `R15.1` 空网络焊盘，网表 Diff 也精确指出 `OP_OUT` 少了 `R15.1`；换成修复后的工程，82 器件 237 焊盘、37 条网络全部通过。”
  2. **案例 2 & 3 + 单元测试一键复现**：
     ```bash
     python examples/run_all_cases.py
     python -m unittest discover -s tests -p "test_*.py" -v
     ```
     *解说*：“一键跑通全部 3 个案例：案例 2 检出电源单端拼写错误网、6mil 过细 `+24V` 电源线和过小丝印；案例 3 自动识别纯网络重命名 `AMP_OUT → ADC_SENSE`；8 项单元与集成测试全部通过，且离线网表与实时 CLI 网表 100% 一致。”
  3. **实时模式演示（可选 15 秒）**：展示嘉立创EDA 客户端打开 T12 工程，终端运行 `lceda-guard audit --sch-uuid 17a41a66fa98453c --pcb-uuid 804248069418db40 --ignore-refs U4 --ignore-pins U2.4`。

---

## 1:40 – 2:05 | ③ 异常处理演示（评审必看项！）
- **画面**：终端演示异常输入处理：
  ```bash
  lceda-guard audit-file does_not_exist.epro2
  echo $LASTEXITCODE   # 展示返回退出码 2，清晰中文错误提示，无堆栈崩溃
  ```
- **口播要点**：
  > “工具对退出码做了规范设计：`0` 代表通过，`1` 代表检出阻断性硬件缺陷方便接入 CI 拦截，`2` 代表文件缺失、归档损坏或客户端未启动等环境异常，会直接给出清晰中文提示而不是崩溃报错。”

---

## 2:05 – 2:40 | ④ 功能完成情况、现有限制与复现方法
- **画面**：切到 GitHub 仓库页面（展示中文 README、ACCEPTANCE.md 验收表、连续 Commit 记录和绿色 GitHub Actions CI 状态）。
- **口播要点**：
  > “目前目标验收表中的核心模块已全部落地并接入 GitHub Actions 自动验证。现有限制也如实写在 README 中：实时模式依赖嘉立创EDA专业版 v4.1+ 客户端，离线模式暂不做铜皮间距等几何 DRC，建议与实时 `audit` 配合使用。复现非常简单，只需 `git clone` 仓库、`pip install -e .` 后运行 `python examples/run_all_cases.py` 即可在 1 秒内离线复现全部 3 个案例。谢谢大家！”
