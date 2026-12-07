# README 图片与结构

## 预览器兼容性（血泪）

| 写法 | 本地预览 | GitHub | 建议 |
|---|---|---|---|
| 原生 HTML `<table>` | ❌ 显示裸标签 | 一般可以 | **不要用**，改 Markdown 表格 |
| `<details>/<summary>` | ❌ 显示裸标签 | 可以折叠 | 不要用，改 `###` 小标题 |
| SVG 图片 | 部分不支持 | 支持 | 转 PNG |
| 外链 shields 徽章 | ❌ 加载失败显示 alt 文字 | 正常 | 可保留，但本地预览会难看 |
| Markdown 表格 + PNG | ✅ | ✅ | **首选** |

结论：README 保持**纯 Markdown + PNG**，不依赖 HTML 和外部资源。

## 图片目录

```
tests/docs/screenshots/
├─ product-record.png / product-insights.png / product-chat.png / product-profile.png
└─ test-coverage.png / test-link-overview.png / test-sampling.png / test-eval-trend.png
```

## 从报告抽图

报告里的图是内联 SVG；用 Python 正则抽取后，用浏览器 headless 转 PNG：

```powershell
# Edge/Chrome headless 截 SVG（按 viewBox 尺寸）
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --headless=new --disable-gpu `
  --hide-scrollbars --window-size=820,400 --screenshot=out.png file:///.../chart.svg
```

- 解析 `viewBox="0 0 W H"` 得到尺寸。
- 截完检查文件大小（>10KB）与能打开。

## 结构规范

README 三章：

1. **功能特性**（含产品截图）
2. **系统介绍**（架构/技术栈/快速开始/命令/API/环境变量/项目结构）
3. **测试与评测**（三个测试模块/图表/运行方式/当前基线）

后面接常见问题、文档索引、协议、贡献、免责。

## 检查清单

- [ ] README 无 `<div>`、`<table>`、`<details>`、`<img>` 等原生 HTML
- [ ] 所有图片路径存在且是 PNG
- [ ] 目录锚点链接可用
- [ ] 改截图后重生成报告不冲突
