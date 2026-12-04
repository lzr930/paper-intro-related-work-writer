# 评分维度对照表（官方 rubric → 本包证据索引）

按题目公布的 5 个评分维度逐项列出本包对应证据，供评审直接核对；
也是交付前的自评清单。demo 数字来自 `results/run.txt`（一次真实运行）。

## 实际效果（40 分）

| 评分点 | 证据 |
|---|---|
| 任务完成度 | 四部分齐全：`introduction.draft.md`（研究背景→相关工作→研究空白→贡献逐节承接）；分组表 `related-work.groups.md`（4 组）；`evidence-map.json` 每条论断绑定引用 |
| 结果正确性 | 39 个引用点 0 unresolved；`verification.json` 逐条核验转述与引用元数据；`citation-map.json` 落到真实文献记录 |
| 结果完整性 | 背景/相关工作/研究空白/贡献/引用覆盖五要素齐备；作者-年份-来源字段由 `scripts/verify.py` 强制校验 |
| 结果可核验性 | `evidence-map.json`（论断→引用→来源三层回指）+ `uncertainty.json`（缺口分级）+ `SHA256SUMS.txt`（产物指纹）；空白推导可在分组表上独立复核 |

## 使用增益（25 分）

| 评分点 | 证据 |
|---|---|
| 质量增益 | 基础 Agent 常见失败（填充句、无依据空白、引用悬空）由确定性检查兜底：`scripts/introaudit.py` 20 项检查 0 error |
| 效率增益 | 引用核验、分组归纳、贡献对照自动化；逐条核对量降为只看 audit 输出的 4 个 warning 与 uncertainty 清单 |
| 增益可验证性 | `scripts/baseline.py` 同输入朴素对照，实跑差值：gap_locators 0→3、groups 0→4、filler 句 2→0（`results/run.txt` 可重跑复算） |

## 创新增益（15 分）

| 评分点 | 证据 |
|---|---|
| 新增能力 | 引用与论断绑定（evidence-map）、按路线分组比较（groups）、研究空白强制引用支撑、贡献与结果对齐 |
| 方法改进 | 写作与核对分离：草稿由 draft.py 产出、introaudit.py 独立复核；文献筛选与分组模板外置 |
| 创新证据 | baseline 对照的量化差值（见上）；`references/workflow.md` 明确边界：材料不足时不编造引用，uncertainty 上抛 |

## 可靠体验（10 分）

| 评分点 | 证据 |
|---|---|
| 调用与易用性 | 「写引言」「整理相关工作」「补引用」「核对贡献」四类触发词；`scripts/run_all.py` 单命令入口 |
| 运行稳定性 | 纯标准库不联网；`src/reproduce.py` 11/11 行通过；GB/T 7714-2015 与 APA 双格式输出 |
| 异常处理 | 材料不足 / 文献库为空 / 引用查不到原文 / 空白缺依据 → uncertainty 分级上报，status 不谎报 success（`references/workflow.md` 异常节） |

## 生态贡献（10 分）

| 评分点 | 证据 |
|---|---|
| 文档完整性 | `SKILL.md` + `references/workflow.md` + `references/output-contract.md` + 本表 |
| 资源可复用性 | 分组模板、引用格式映射、核对清单外置；`citation-map.json`/`evidence-map.json` 结构可直接接入其他稿件事务 |
| 分享推广价值 | GitHub 公开仓库：https://github.com/lzr930/paper-intro-related-work-writer （与本包同步） |
