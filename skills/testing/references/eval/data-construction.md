# 评测数据构造与题库维护

数据文件：`tests/agent_eval/question_bank.json`（22 题 = 17 单轮 + 5 多轮）。校验器：`tests/agent_eval/verify_bank.py`。

## 题库结构

顶层是数组，每题一个对象：

```json
{
  "id": "Q1",
  "type": "single_turn | multi_turn",
  "source": "manual | ai",
  "added_at": "2026-11-30",
  "turns": [
    {
      "q": "问题原文",
      "expect_tools": ["get_exercises"],
      "expect_params": {"start_date": "2026-11-01", "end_date": "2026-11-30"},
      "expect_facts": ["2 条", "合计 350"],
      "forbidden": ["数组", "null", "接口", "工具返回"],
      "stability": "L1",
      "manual_check": false,
      "manual_reason": ""
    }
  ],
  "preset_history": [{"role": "user", "content": "..."}]
}
```

## 字段语义

| 字段 | 说明 |
|---|---|
| `expect_tools` | 必须调用的工具；默认"超集"匹配（实际调用 ⊇ 期望），`exact_tools: true` 时要求完全相等且顺序匹配 |
| `expect_params` | 参数逐项相等；`xxx_is_minimum: true` 表示"≥"；日期区间建议配动态计算（见下） |
| `expect_facts` | 事实点；数字必须能在工具轨迹里找到（防幻觉）；特殊串（`免责≤1 句`、`2026-11 区间`）走专用规则 |
| `forbidden` | 违禁词表（内部标识、来源行、工具名、null/数组等） |
| `stability` | `L1` = 数字敏感题（签名额外校验期望数字）；`L2` = 普通事实 |
| `manual_check` | 预测/未来类事实，自动不判（返回 `None`，不进分母） |
| `preset_history` | 多轮题预置历史（用于污染历史/指代链场景） |

## 相对日期（最容易腐烂的地方）

- 题库里写死日期（"2026-11-01~11-30"）会随时间腐烂；评测 harness 会按题目日期动态重算，但仍会输出 WARNING。
- **verify_bank 只核事实，不核参数**：每次跑评测前人工核对 `check_expect_params_freshness` 的 WARNING（Q8/Q10 常见）。
- 涉及"这个月/上周/上周天"的题，期望参数必须用动态计算（`dynamic_expect_params`），不要手写死。

## 判定单元口径

- 22 题 → 17 个默认判定单元：8 道单轮（Q1–Q8）+ 9 个多轮回合（M1 3 回合 + M2 1 + M3 2 + M4 2 + M5 1）。
- 回答准确率/幻觉率分母 = 16（排除 M1-T2 人工核对）；多轮整例分母 = 5（整题所有回合全过才算通过）。
- 扩展题 Q9–Q17 不进默认回归；发布前手动跑。

## 加题流程（bad case 必进题库）

1. 真实 bad case（用户报/线上日志）→ 先写进题库（`source: manual`，注明日期与来源 chat_log id）。
2. 设计三件事：期望工具/参数、期望事实（可被真库复核）、违禁词。
3. 跑 `verify_bank.py` 确认事实与真库一致（20/20）。
4. 跑该题 repeat 3：先确认模型当前确实失败（复现），再修产品/判定。
5. 修完后该题必须转 ✅，并记录到 `eval-findings.md` 与功能测试文档的问题表。
6. 更新所有引用题数的地方：`tests/docs/agent-metrics-eval.md` §3、报告（自动读 JSON）、README 的"22 题"。

## 设计原则

- **一题一考点**：工具、参数、事实、格式分开测，别把多个断言塞一题。
- **事实必须可复核**：写进 `expect_facts` 的数字/日期必须能从真库或工具轨迹验证。
- **禁止项要具体**：`null`、`数组`、`接口`、`数据表`、`工具返回`、`search_articles` 这类泄底词。
- **多轮题必须有 preset_history**：否则测不出污染自我强化；M2/M5 就是这类。
- **人工核对题要克制**：只有未来/预测类才用 `manual_check`，且要写 `manual_reason`。
