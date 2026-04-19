# Honcho MCP Server for Claude Code

让 Claude Code 拥有跨会话持久记忆的 MCP 服务器。

## 功能特性

- 🔮 **持久记忆** - Claude 记住你的身份、偏好、历史对话
- 🔍 **语义搜索** - 快速检索相关记忆
- 🧠 **LLM 推理** - 使用 `peer.chat()` 进行智能推理查询
- ⚡ **自动同步** - Hook 自动将对话同步到 Honcho 云端
- 🎯 **可配置** - 支持多种记忆策略和观察模式

## 与 Hermes Agent 对齐

完整实现 Hermes Agent 的 Honcho 集成配置：

| 配置项 | 功能 |
|--------|------|
| `sessionStrategy` | 会话策略 |
| `observationMode` | 观察模式 |
| `dialecticCadence` | 自动推理频率 |
| `recallMode` | 回忆模式 |

## 安装

### 1. 安装依赖

```bash
pip install honcho-ai requests mcp
```

### 2. 获取 Honcho API Key

1. 访问 [app.honcho.dev](https://app.honcho.dev) 注册账号
2. 在 API Keys 页面创建 API Key

### 3. 创建配置文件

```bash
mkdir -p ~/.claude
cp honcho.json.example ~/.claude/honcho.json
```

编辑 `~/.claude/honcho.json`，填入你的 API Key：

```json
{
  "baseUrl": "https://api.honcho.dev",
  "apiKey": "your-api-key-here",
  "workspace": "my-workspace",
  "peerName": "user",
  "aiPeer": "assistant"
}
```

### 4. 配置 Claude Code

将 MCP Server 添加到 Claude Code 的 MCP 配置中：

**方式一：项目级配置**

在项目目录 `.claude/settings.local.json`：

```json
{
  "mcpServers": {
    "honcho": {
      "command": "python",
      "args": ["/path/to/honcho_mcp_server.py"]
    }
  }
}
```

**方式二：用户级配置**

在 `~/.claude/settings.json` 中添加。

### 5. 安装 Hook（可选）

将 `honcho-record.py` 放到项目目录 `.claude/hooks/` 下。

在 `.claude/settings.json` 中添加：

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python \"$CLAUDE_PROJECT_DIR/.claude/hooks/honcho-record.py\"",
            "async": true
          }
        ]
      }
    ]
  }
}
```

## MCP 工具

| 工具 | 功能 |
|------|------|
| `honcho_profile` | 获取/更新用户画像 |
| `honcho_search` | 语义搜索记忆 |
| `honcho_reasoning` | LLM 推理查询 |
| `honcho_context` | 获取完整会话上下文 |
| `honcho_conclude` | 写入/删除持久结论 |
| `honcho_remember` | 写入消息让 Deriver 自动处理 |

## 配置说明

```json
{
  "baseUrl": "https://api.honcho.dev",
  "apiKey": "your-api-key",
  "workspace": "your-workspace",
  "peerName": "user",
  "aiPeer": "assistant",
  "recallMode": "hybrid",
  "writeFrequency": "async",
  "sessionStrategy": "per-directory",
  "dialecticReasoningLevel": "low",
  "dialecticDynamic": true,
  "dialecticCadence": 20,
  "dialecticMaxChars": 600,
  "messageMaxChars": 25000,
  "observation": {
    "user": { "observeMe": true, "observeOthers": true },
    "ai": { "observeMe": true, "observeOthers": true }
  }
}
```

### 配置项详解

| 配置项 | 说明 | 可选值 |
|--------|------|--------|
| `recallMode` | 回忆模式 | `hybrid`/`context`/`tools` |
| `sessionStrategy` | 会话策略 | `global`/`per-directory`/`per-session` |
| `dialecticCadence` | 自动推理间隔（轮数） | 数字，如 20 |
| `dialecticReasoningLevel` | 推理深度 | `minimal`/`low`/`medium`/`high`/`max` |
| `observation` | 观察配置 | 每个用户/AI的观察设置 |

## 费用说明

Honcho Cloud 定价：

| 功能 | 价格 |
|------|------|
| 消息存储 + Deriver 推理 | $2.00/M tokens |
| `context()` | 免费 |
| Dreaming | 免费 |
| `peer.chat()` 推理 | $0.001-$0.50/次（根据深度） |

## 与其他项目对比

| 项目 | 特点 |
|------|------|
| **本项目** | 完整 MCP Server + Hook + Hermes 配置对齐 |
| [Brain](https://github.com/yours2grab/Brain) | Honcho + Obsidian 三层系统 |
| [honcho-ai](https://github.com/dadamschi/honcho-ai) | 企业治理 MCP |

## 参考

- [Honcho 官方文档](https://docs.honcho.dev)
- [Claude Code 文档](https://docs.anthropic.com/claude-code)
- [MCP 协议](https://modelcontextprotocol.io)

## License

MIT
