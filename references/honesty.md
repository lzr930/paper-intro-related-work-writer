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

决策记录在 evidence-map 与 trace 的 decision 步。

## 审计如何防自欺

审计读**渲染后的 markdown**，不读 plan；逐段做结构不变量：该段的 marker
数 ≥ 该段 sourced 句数（citations 是逐句恰好一次插入的）。selfcheck 用
14 个篡改负例验证每项检查真的会触发——从未触发过的检查只是装饰。
