# paper-intro-related-work-writer

> 公开仓库：https://github.com/lzr930/paper-intro-related-work-writer （与本包同步）。
> 评分维度逐项对照表：`references/quality-rubric.md`；输出契约：`references/output-contract.md`。

把"引言与相关工作写作"做成可核验的管线：**立得住、分得清、说得实、对得上**。

从一份事实底稿（已发表综述）+ 一个文献库出发，产出四个小节齐全、每句可追溯的
引言草稿：

- **立得住**：背景句全部落到具体文献，拦截"has received considerable attention"
  式空转铺垫；
- **分得清**：相关工作按路由分组（路由不重叠、划分整个库），每组在同一维度上比较；
- **说得实**：研究空白只引用事实底稿里**真实存在**的局限性陈述（带
  `src-block@start-end` locator，审计会重放核对）；无引用无 hedge 的断言句
  直接丢弃、写入 uncertainty；
- **对得上**：贡献条目预绑定 evidence locator；转述句对文献题名/摘要做 idf
  覆盖核验；编号按正文首现推导，GB/T 7714—2015 / APA 7 / Vancouver 三样式。

## 一次运行

```bash
python scripts/run_all.py --input examples/demo-case/input \
    --work .t/w --out examples/demo-case/output
```

示例结果（真实 CC BY 综述 Frontiers in Chemistry 2026 + 39 条真实文献）：

```
citations: 39 slots (0 unresolved) | groups: 4 | audit: 20 checks, 0 error, 4 warning
status: success | 11 outputs | 0.3s
```

## 自证三层

| 层 | 命令 | 内容 |
|---|---|---|
| 管线内审计 | （自动） | 20 项检查，读渲染后文本 |
| 篡改自检 | `python scripts/selfcheck.py --input examples/demo-case/input --work .t/w --out examples/demo-case/output` | 审计重放必须与 qa-report 一致 + 14 个故意缺陷必须被指定检查捕获，17/17 |
| 包级复现 | `python src/reproduce.py` | 预算（≤50 文件/≤500KB/≤2MB）、语法、两次运行逐字节一致、示例一致、docx 可解析，11/11 |
| 基线对照 | `python scripts/baseline.py --input examples/demo-case/input --out examples/demo-case/output` | 朴素正则方案：2 处空转铺垫、0 分组、0 空白 locator、0 审计 |

## 目录

```
scripts/        citelib manuscript library dedup evidence groups draft cite match
                render introaudit run_all selfcheck baseline（纯标准库）
assets/         styles.json（三样式的标记/作者/审计规则）
examples/       demo-case：输入 + 13 个产物（--built-at 固定，可逐字节复现）
src/            reproduce.py（包级体检）
references/     workflow（含分组比较） / output-contract（含诚实性模型）
environment/    resources.yaml（运行时契约）
```

详见 `SKILL.md`（Agent 调用入口）与 `references/`。

## 数据来源

示例语料：Frontiers in Chemistry 2026 综述（Europe PMC PMC13576254，CC BY 4.0）
+ Crossref 元数据。运行零联网、零第三方依赖。

## License

MIT（代码）；示例语料遵守其原始许可（CC BY 4.0）。
