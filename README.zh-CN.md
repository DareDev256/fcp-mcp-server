# Final Cut Pro 的 AI 剪辑工具 · fcp-mcp-server

**用一句话告诉 Claude 怎么剪，让它帮你改时间线。**

这是一个读写 FCPXML 的 MCP 服务。剪辑通过 FCPXML 文件来回交接，无需安装 Final Cut Pro 插件，也不会给应用本体打补丁。

## 快速安装

在终端运行这条命令，将 MCP 服务添加到 Claude Code。

```bash
claude mcp add fcpxml -e FCP_PROJECTS_DIR=~/Movies -- uvx fcp-mcp-server
```

如果还想用节拍检测和本地 Whisper 转写来剪辑，改用下面这条命令。

```bash
claude mcp add fcpxml -e FCP_PROJECTS_DIR=~/Movies -- uvx --from "fcp-mcp-server[intelligence,transcribe]" fcp-mcp-server
```

也可以把 MCP 服务和 FCPXML 技能一起装好。在 Claude Code 里输入 `/plugin install` 那行，或在终端运行 Codex 的命令。

```bash
# Claude Code 2.1.275 or later
/plugin install fcpxml-mcp --marketplace DareDev256/fcp-mcp-server

# Codex
codex plugin marketplace add DareDev256/fcp-mcp-server
codex plugin add fcpxml-mcp@fcp-mcp-server
```

## 怎么用

在 Final Cut Pro 里选中要处理的项目，点「文件 → 导出 XML…」（`File > Export XML…`）。把导出的文件路径发给 Claude，直接说你想怎么剪。改好后，把输出的 FCPXML 导回 Final Cut Pro 看效果。

## 能做什么

可以检查时间线和切点、找素材、修剪或拆分片段、剪掉静音、加标记，也能做粗剪、调关键帧和变速。支持 MCP Apps 的客户端还能在对话里显示带缩略图和波形的时间线。

可以直接对 Claude 这么说。

- “我昨天在这块 SSD 上拍了哪些素材？”
- “把这段采访里的静音都剪掉。”
- “你剪过的地方，交稿前把每个切点的前后画面都检查一遍。”
- “检查一下时间线，顺手把闪帧修掉。”
- “按这份转写稿加上章节标记。”
- “把 Interview 里的素材粗剪成 60 秒，再推送到 Final Cut Pro。”

## 安全与撤销

- 每次写入都会记到日志里，可以撤销。
- 写入时可用 `expected_sha256` 核对文件。如果文件在读取后被改过，校验会拒绝写入，避免覆盖新改动。
- 付费生成会先报价，只有在你确认（`confirm=true`）之后才会开始。

## 兼容性

支持 Mac 版 Final Cut Pro 10.4–12.4，13.0 已做部分验证。需要 Python 3.10–3.12 和支持 MCP 的客户端。iPad 版暂不支持。

完整说明请看[英文 README](README.md)。欢迎用中文提 issue。
