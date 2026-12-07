# 守卫测试

目的：把"文档与生成器不一致"变成 pytest 红灯。实现：`tests/scripts/test_report_generation.py`。

## 断言清单

| # | 断言 | 防的事故 |
|---|---|---|
| 1 | 当前基线文件 = `eval-runs/` 文件名倒序第一个完整 run | 报告永远显示旧基线 |
| 2 | 趋势轮次 = §2.3 全部 R 行，连续 R1..Rn（n≥9） | 新增轮次触发固定断言崩溃 |
| 3 | 采样组 = §2.2 全部 D 行，基线 = D1 | 采样图表混入历史组 |
| 4 | 模型选型基线编码 = §2.1 DeepSeek 行编码，且无旧编码 | 图里永远 D1 |
| 5 | 题库题数 = `question_bank.json` | 写死 20 题 |
| 6 | 「总结」非空、「评测结论」存在 | 总结空白 |
| 7 | 三张图均有耗时柱 + ms 右轴 + 基线横线 | 图表退化 |
| 8 | 全文不含过期文案（如「当前采样基线为 R9」） | 文案过期 |

## 写法要点

```python
import os, subprocess, sys
env = dict(os.environ)
env['REPORT_OUTPUT'] = str(tmp_path / 'report.html')
subprocess.run([sys.executable, '-X', 'utf8', 'scripts/build_test_report.py'],
               check=True, env=env, cwd=root)
html = (tmp_path / 'report.html').read_text(encoding='utf-8')
assert '当前基线文件' in html
```

- 生成到 `tmp_path`，**不要覆盖仓库里的报告**。
- 独立解析文档（不要复用生成器的函数），否则两边一起错时测试照样绿。
- 失败信息写清楚"文档哪里改了、生成器哪里没跟上"。

## 维护

- 评测文档结构变化时，先改测试期望，再改生成器。
- 新增图表/区块时，加一条断言。
- 守卫测试本身也要过全量 pytest（只增不减）。
