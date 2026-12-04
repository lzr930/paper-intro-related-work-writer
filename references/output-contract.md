# 输出契约

## result.json（顶层字段）

| 字段 | 说明 |
|---|---|
| `case_id` / `status` / `built_at` / `style` | status ∈ success / partial / failed |
| `manuscript` | 来源 draft：块数、句数 |
| `citations` | slots / inserted / resolved / unresolved / needs_review / numbering_order |
| `bibliography` | input_records → records（去重后）→ listed（编号条目数） |
| `grouping` | groups / ungrouped / dimension |
| `contributions` | supplied / with_evidence |
| `verification` | grouped_records、cited 记录数 |
| `uncertainty` | items 总数 + by_kind 分布 |
| `changes` | 输入哈希与改动说明 |
| `qa` | checks / errors / warnings |
| `actions` | 六类动作状态（background / related_work / gap / contributions / citation_binding / dedup） |
| `pipeline` | 逐步状态 |
| `outputs` | 逐产物 path / bytes / sha256 |
| `sources` | 事实底稿与文献库的哈希、格式、记录数 |

## 产物清单（13 个）

| 文件 | 内容 |
|---|---|
| `introduction.draft.md` | 四小节草稿 + References（GB/T 7714—2015 顺序编码上标） |
| `introduction.draft.docx` | Word 版，真实 superscript run，6 部件全部可解析（运行时生成，不随示例包提交） |
| `introduction.draft.html` | 内嵌 CSS 预览 |
| `references.<style>.txt` | `[n] AUTHORS. Title[J]. Container, year, vol(iss): pages. DOI:…` |
| `related-work.groups.md` / `.json` | 分组比较表（members / method_terms / limitation_cues） |
| `evidence-map.json` | 逐句：section / role / tag / cites / support_record / support_score / locator |
| `citation-map.json` | 逐槽：slot_id / kind / records / status / 所在句 |
| `uncertainty.json` | 丢弃句（sentence_dropped_unsupported）、未解析引用、未分组记录、缺字段记录、limits |
| `change-log.json` | 输入哈希 + "从零起草，每句见 evidence-map" |
| `qa-report.json` | 20 项审计明细（id / level / pass / count / detail） |
| `result.json` | 上述汇总 |
| `SHA256SUMS` | 全部产物哈希（示例包内以 `SHA256SUMS.txt` 后缀随包） |

## evidence-map 的关键列

- `tag`：sourced / judgment（needs_review 不会出现在 entries 里，只在 dropped）；
- `support_score`：该句与所引文献题名/摘要的 idf 覆盖分（<0.35 触发审计 error，
  <0.5 计 warning）；
- `locator`：空白引句与贡献条目的 `src-…@start-end`，审计会重放。

## 可复现性

`--built-at` 固定后两次运行逐字节一致（docx 的 zip 部件时间戳固定
1980-01-01）；`src/reproduce.py` 校验预算（≤50 资源文件 / 单文件 ≤500KB /
合计 ≤2MB）、UTF-8、语法、确定性、示例一致、docx 可解析、selfcheck、基线。

---

# 诚实性模型：每句话的三种命运

草稿里不允许出现"来源不明的断言"。每句在渲染前被打上 tag，按 tag 决定命运：

| tag | 条件 | 去向 |
|---|---|---|
| `sourced` | 句内带引用（作者-年份或 keyed）或带 locator / evidence | 写入 |
| `judgment` | 无引用但含 hedge（may / appears / in the authors' view …），或为结构性陈述（如分组说明） | 写入 |
| `needs_review` | 含断言词（demonstrates / novel / outperforms / first …）且无引用无 hedge | **丢弃**，进 uncertainty |

断言词表与 hedge 表见 `scripts/evidence.py`（ASSERTIVE / HEDGES）。

## 为什么"丢弃"而不是"标注保留"

断言句一旦进入正文，读者就会把它当作事实；`[作者判断]` 标签在投稿排版里
几乎必然丢失。丢弃并在 uncertainty.json 里给出原句与原因，作者补一条引用
或改写后重跑即可——代价最小且不可逆错误为零。

## 研究空白的原料限制

空白节只允许两种句子：

1. 引句句：`The material states it directly: "…" src-manuscript/b0007@2607-2734.`
   ——引号内是底稿原句的前 22 个词（词边界截断），locator 由审计
   `GAP_LOCATORS_RESOLVE` 重放核对（块存在、偏移落在块内、roundtrip 取回
   同一文本）；
2. 引导句（judgment）：概括 cue 数量，不做具体断言。

底稿没有局限性陈述时写"no gap is asserted"——宁可交一份没有空白节的草稿，
也不交一份编出来的空白。

## keyed 引用：拒绝静默猜配

三种情况作者-年份串必然猜配，改用 `\cite{raw_key}`：

1. 同姓同年重复（Sheldon 2017 / 2017a——去重时已判定"同作者同年不同题"
   是最贵的误合并，两个都保留）；
2. 姓氏含空格（Van Aken——叙述式匹配只取单 token）；
3. 姓氏含连字符（Jimenez-Gonzalez——实测被拆成 "Gonzalez" 后歧义解析到
   Henderson 2011，同号错误）。

决策记录在 evidence-map 的 decision 步。

## 审计如何防自欺

审计读**渲染后的 markdown**，不读 plan；逐段做结构不变量：该段的 marker
数 ≥ 该段 sourced 句数（citations 是逐句恰好一次插入的）。selfcheck 用
14 个篡改负例验证每项检查真的会触发——从未触发过的检查只是装饰。
