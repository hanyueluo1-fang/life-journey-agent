# 项目入口（Claude Code）

Agent 工作规则以仓库根目录的 @../AGENTS.md 为准；进度与需求以 @../plan.md 为唯一来源。

## 常用文档

- 功能测试策略：@../tests/docs/functional-test-strategy.md
- Agent 链路测试：@../tests/docs/agent-link-test.md
- 效果评测主文档：@../tests/docs/agent-metrics-eval.md
- 评测问题与演进：@../tests/docs/eval-findings.md
- 报告生成规范：@../tests/docs/report-spec.md

## Skills

- `.claude/skills/agent-eval/`：评测全流程（题库构造/五关判定/基线/报告），含辅助脚本。
  DSH 通过 `.dsh/skills/agent-eval` 的 junction 指向同一份文件，不要复制第二份。

## 铁律（摘自 AGENTS.md）

1. 不擅自 `git commit`/`push`，提交前问用户。
2. 身份只从 token 取；请求体里的身份字段一律忽略。
3. 新增数据访问方法必须连真库冒烟。
4. 不改 `.env`、不硬编码凭证、不新增第三方依赖。
5. 跑评测前先 `verify_bank.py` + 人工核对相对日期；采样用 repeat 3。
6. 全量测试默认配置、无参数跑通，只增不减。
