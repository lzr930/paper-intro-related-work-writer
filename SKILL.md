---
name: paper-intro-related-work-writer
description: >
  Draft the four introduction sections — research background, grouped related
  work, research gap, contributions — strictly from a fact-base manuscript and
  a bibliographic library. Every claim is bound to a citation or an explicit
  author-judgement tag; the gap is derived from limitation statements that
  exist in the material with locators; contributions trace to evidence.
  Outputs GB/T 7714-2015 / APA 7 / Vancouver. Offline, stdlib-only, one command.
---

# 引言与相关工作写作 Skill（paper-intro-related-work-writer）

## 用途

从两份输入——**事实底稿**（manuscript，已发表综述或论文）与**文献库**
（library.bib/.ris/.json）——起草论文的引言与相关工作部分，四个小节齐全且
彼此承接：研究背景、相关工作（分组比较）、研究空白、贡献。写作纪律由
四个考察点约束：

| 考察点 | 本 Skill 的实现 |
|---|---|
| 立得住 | 背景句必须落到具体文献；正则级拦截"受到广泛关注/has received attention"式空转铺垫（STANDS_NO_FILLER） |
| 分得清 | 按路由分组（case.json 提供 keyword 路由，或自动派生）；路由互不重叠、划分整个文献库；每组在**同一维度**上比较（GROUPED_PARTITION / GROUPED_DIMENSION_STATED） |
| 说得实 | 研究空白只从事实底稿里**真实存在**的局限性陈述引出，逐条带 `src-…@start-end` locator；无凭据的断言句直接丢弃并写入 uncertainty（GAP_LOCATORS_RESOLVE / GAP_FROM_LIMITATIONS / STANDS_EVERY_CLAIM_BOUND） |
| 对得上 | 贡献条目由 case 预绑定 evidence locator，逐条回溯（CONTRIBUTION_LOCATORS_RESOLVE）；转述句与文献题名/摘要做 idf 覆盖核验（PARAPHRASE_SUPPORT） |

## 调用方式

```bash
python scripts/run_all.py --input <input_dir> --work <work_dir> --out <output_dir> \
    [--built-at 2026-12-04T00:00:00Z]
```

输入目录（`discover` 按文件名兜底）：

| 文件 | 必需 | 说明 |
|---|---|---|
| `case.json` | 是 | `case_id`、`style`（gbt7714-2015 / apa-7 / vancouver）、`routes`（可选分组路由）、`contributions`（可选贡献条目+evidence）、`group_dimension` |
| `manuscript.md`（或 .txt/.tex/.pdf） | 是 | 事实底稿 |
| `library.bib`（或 .ris/.json/.txt，也可带 .txt 双后缀） | 是 | 文献库；重复条目先合并；格式按扩展名或内容嗅探 |
| `task.md` | 否 | 任务说明，供 Agent 理解 |

退出码：0 成功（warning 不影响）；1 审计有 error；2 缺输入；3 输入不可读。

## 输出

`introduction.draft.md / .docx / .html`（.docx 为运行时产物，不随示例包提交）、`references.<style>.txt`、
`related-work.groups.{md,json}`（分组比较表）、`evidence-map.json`
（逐句：tag=sourced/judgment、支撑文献、覆盖分、locator）、
`citation-map.json`、`uncertainty.json`、`change-log.json`、
`qa-report.json`、`result.json`、`SHA256SUMS`（示例包内以 `SHA256SUMS.txt` 后缀随包，运行时仍为 `SHA256SUMS`）。

## 处理流程

`intake → dedup → group → draft → bind → render → audit → assemble`

1. **dedup**：同 DOI / 题名+作者重合 / 预印本-正式版合并，保留依据；
2. **group**：每条文献归入第一条命中的路由，组不重叠、划分整个库；
3. **draft**：三句来源——文献元数据（带引用）、底稿局限性引句（带 locator）、
   case 贡献（预绑定 evidence）；无引用无 hedge 的断言句**不写**，进 uncertainty；
4. **bind**：作者-年份解析；同姓同年重复（如 Sheldon 2017/2017a）与多词姓氏
   （Van Aken / Jimenez-Gonzalez）改用 keyed 引用，避免静默猜配；
5. **render**：GB/T 7714—2015 顺序编码上标 / APA-7 / Vancouver，编号按正文
   首现推导（编号是视图不是字段）；
6. **audit**：20 项检查（10 error 级 + 3 warning 级结构项 + 7 声明项），全部
   读**渲染后文本**而非中间 plan。

## 异常处理

- 事实底稿无局限性陈述 → 空白节写"no gap asserted"免责声明，不编空白；
- case 未提供 contributions → 显式声明"不发明贡献"，action 记 declined；
- 文献 <3 条 → LIBRARY_SMALL 警告；
- 解析歧义 → keyed 引用或 needs_review，绝不猜。

## 自查方法

```bash
python scripts/selfcheck.py --input examples/demo-case/input \
    --work <work> --out examples/demo-case/output   # 17/17：审计重放一致 + 14 个篡改负例全部被捕获
python src/reproduce.py                              # 11/11：预算/语法/两次运行逐字节一致/示例一致/docx
```

## 适用与限制

- 适用：markdown/LaTeX/text 底稿 + BibTeX/RIS/CSL-JSON 文献库；离线运行；
- 支持语言：中英题名均可用（fold 归一）；产物语言跟随后端语料（示例为英文）；
- 限制（已写入 uncertainty.limits）：转述支撑只对题名/摘要词面；局限 cue 是
  词法级的；分组关键词来自 case 配置；不联网核验元数据。
