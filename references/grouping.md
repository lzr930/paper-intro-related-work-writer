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
