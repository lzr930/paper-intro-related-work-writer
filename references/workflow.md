# 工作流：从事实底稿到四小节草稿

```
intake → dedup → group → draft → bind → render → audit → assemble
```

## intake
按文件名发现 `case.json`、manuscript、library；`case.json` 提供
`style`（三选一）、`routes`（分组路由，可选）、`contributions`（可选）。
退出码 2 = 缺输入，3 = 不可读。

## dedup
同 DOI 合并；题名 jaccard ≥0.85 且一方为预印本按 version 合并（保留两个 DOI）；
同作者同年不同题**拒绝**合并并写依据（误合并不可逆，宁多一条）。

## group
- 显式路由：`case.routes` 的 `any_of` 正则逐条匹配题名+摘要（前 800 字），
  **每条文献归入第一条命中的路由**——组不重叠，划分整个库；
- 派生路由（无配置）：按题名共享 idf 词聚类，标签即共享词；
- 未命中任何路由的记录进 `ungrouped`（warning 声明，不硬塞）。

## draft
每句只允许三种来源：
1. **文献元数据**：`{label} ({year}) reported on {题名原文}. in {期刊}．`——
   题名逐字保留，转述核验（idf 覆盖）因此有意义；
2. **底稿局限性引句**：`The material states it directly: "…" src-…@s-e.`——
   整句截断在词边界，locator 由审计重放核对；
3. **case 贡献**：预绑定 evidence locator，逐条渲染。

tag 规则：有引用或 locator → `sourced`；有 hedge 无引用 → `judgment`；
断言词（demonstrates/novel/…）且无引用无 hedge → `needs_review` → **丢弃**。

## bind
- 作者-年份解析：精确 → 组作者 → ±1 年容差 → 消歧（覆盖分差 <0.05 判 ambiguous）；
- **keyed 引用**：同姓同年重复、含空格/连字符的姓氏（Van Aken、Jimenez-Gonzalez）
  直接 `\cite{raw_key}`——作者-年份串在这些场景必然猜配；
- 编号：`cite.number` 从渲染顺序推导，编号是视图不是字段。

## render
三样式（styles.json 驱动）；markdown/html/docx 由同一份 plan 渲染；docx
直写 OOXML（6 部件，zip 时间戳固定 1980-01-01 保证逐字节复现）。

## audit（20 项，读渲染后文本）
error 级：STANDS_NO_FILLER、STANDS_EVERY_CLAIM_BOUND（每段 marker 数 ≥
sourced 句数）、GROUPED_MIN / DIMENSION_STATED / PARTITION、
PARAPHRASE_SUPPORT（≥0.35）、GAP_MIN_QUOTES(≥2) / LOCATORS_RESOLVE /
FROM_LIMITATIONS、CONTRIBUTION_LOCATORS_RESOLVE、NO_FABRICATED_RECORDS、
MARKER_RESOLVES、NUMBERING_CONTIGUOUS、LIST_MATCHES_MARKERS、
GROUP_HAS_SENTENCES。
warning 级（声明式）：UNCITED_RECORD、PARAPHRASE_WEAK、UNGROUPED_RECORD、
LIBRARY_SMALL、SECTION_MIN_SENTENCES。

## 失败处理
| 情况 | 行为 |
|---|---|
| 底稿无局限性陈述 | 空白节写免责声明，不编空白 |
| case 无 contributions | 显式声明"不发明"，action=declined |
| 文献库同姓同年冲突 | keyed 引用 |
| 作者-年份无法解析 | 不猜；slot needs_review，uncertainty 记录 |

---

# 分得清：分组与比较

"按时间顺序逐篇罗列"是相关工作最常见的失败模式。本 Skill 的分组是**划分**
（partition）而不是**标注**（annotation）：每条文献恰好属于一个路由，组的大小
之和等于库的大小，因此组间比较在结构上成立。

## 路由配置（case.json）

```json
{"id": "grp-activation",
 "label": "Catalytic and activation routes",
 "dimension": "how the reaction is driven",
 "any_of": ["catalys", "claisen.schmidt", "ultrasound", "microwave", ...]}
```

- `any_of`：正则列表，匹配题名 + 期刊 + 摘要前 800 字（fold 后）；
- **先命中先得**：路由顺序有意义——把更具体的路由放前面
  （demo 中 activation 在 media 之前，否则"microwave-assisted solvent-free"
  会掉进 media）；
- `dimension`：该组比较的维度，审计要求非空（GROUPED_DIMENSION_STATED）。

## 比较表（related-work.groups.json）

每组一行，四列：members、method_terms（题名中的方法词）、limitation_cues
（成员摘要里的局限标志词，逐条带成员 id）、n。

注意：limitation_cues **只引用成员摘要里真实出现的标志词**（however /
remains / limited to / lack …），这是研究空白节的唯一原料来源——比较表里
没有的缺陷，草稿不许说。

## 质量要点

1. 路由词表要**可复核**：每个成员落组的原因可以从"哪条正则命中了题名/摘要"
   直接解释；
2. 组数 ≥2（GROUPED_MIN）；空组不出现在输出里；
3. 未分组记录诚实声明（UNGROUPED_RECORD warning），不为了凑整硬塞；
4. demo 中的 4 组划分：activation 17 / media 2 / metrics 11 / bioactivity 7，
   ungrouped 2（1922 年无作者条目 + 硼试剂合成）。
