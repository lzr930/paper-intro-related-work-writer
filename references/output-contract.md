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
| `introduction.draft.docx` | Word 版，真实 superscript run，6 部件全部可解析 |
| `introduction.draft.html` | 内嵌 CSS 预览 |
| `references.<style>.txt` | `[n] AUTHORS. Title[J]. Container, year, vol(iss): pages. DOI:…` |
| `related-work.groups.md` / `.json` | 分组比较表（members / method_terms / limitation_cues） |
| `evidence-map.json` | 逐句：section / role / tag / cites / support_record / support_score / locator |
| `citation-map.json` | 逐槽：slot_id / kind / records / status / 所在句 |
| `uncertainty.json` | 丢弃句（sentence_dropped_unsupported）、未解析引用、未分组记录、缺字段记录、limits |
| `change-log.json` | 输入哈希 + "从零起草，每句见 evidence-map" |
| `qa-report.json` | 20 项审计明细（id / level / pass / count / detail） |
| `result.json` | 上述汇总 |
| `SHA256SUMS` | 全部产物哈希 |

## evidence-map 的关键列

- `tag`：sourced / judgment（needs_review 不会出现在 entries 里，只在 dropped）；
- `support_score`：该句与所引文献题名/摘要的 idf 覆盖分（<0.35 触发审计 error，
  <0.5 计 warning）；
- `locator`：空白引句与贡献条目的 `src-…@start-end`，审计会重放。

## 可复现性

`--built-at` 固定后两次运行逐字节一致（docx 的 zip 部件时间戳固定
1980-01-01）；`src/reproduce.py` 校验预算（≤50 资源文件 / 单文件 ≤500KB /
合计 ≤2MB）、UTF-8、语法、确定性、示例一致、docx 可解析、selfcheck、基线。
