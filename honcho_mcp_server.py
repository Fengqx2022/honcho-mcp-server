"""
Honcho MCP Server for Claude Code
让 Claude Code 能够读写 Honcho 记忆系统

配置文件: ~/.claude/honcho.json
功能对标 Hermes Agent 的 Honcho 集成
"""

import json
import threading
from pathlib import Path
from typing import Optional
import requests
from mcp.server.fastmcp import FastMCP

# 配置文件路径
CONFIG_FILE = Path.home() / ".claude" / "honcho.json"
STATE_FILE = Path.home() / ".claude" / "honcho-state.json"


def load_config() -> dict:
    """加载配置文件"""
    defaults = {
        "baseUrl": "https://api.honcho.dev",
        "apiKey": "",
        "workspace": "my-workspace",
        "peerName": "user",
        "aiPeer": "assistant",
        "recallMode": "hybrid",
        "writeFrequency": "async",
        "sessionStrategy": "per-directory",
        "dialecticReasoningLevel": "low",
        "dialecticDynamic": True,
        "dialecticCadence": 20,
        "dialecticMaxChars": 600,
        "messageMaxChars": 25000,
        "dialecticMaxInputChars": 10000,
        "contextTokens": None,
        "observation": {
            "user": {"observeMe": True, "observeOthers": True},
            "ai": {"observeMe": True, "observeOthers": True}
        }
    }

    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            config = json.load(f)
            for key in defaults:
                if key not in config:
                    config[key] = defaults[key]
            return config
    return defaults


def load_state() -> dict:
    """加载状态文件（turn count 等）"""
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"turnCount": 0, "lastDialecticTurn": -999}


def save_state(state: dict):
    """保存状态文件"""
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception:
        pass


# 加载配置和状态
CONFIG = load_config()
STATE = load_state()

# Honcho 配置
HONCHO_API = CONFIG["baseUrl"]
HONCHO_API_KEY = CONFIG["apiKey"]
WORKSPACE_ID = CONFIG["workspace"]
USER_PEER_ID = CONFIG["peerName"]
AI_PEER_ID = CONFIG["aiPeer"]
OBSERVATION = CONFIG["observation"]

# Dialectic 配置
DIALECTIC_CADENCE = CONFIG.get("dialecticCadence", 20)
DIALECTIC_REASONING_LEVEL = CONFIG.get("dialecticReasoningLevel", "low")
DIALECTIC_DYNAMIC = CONFIG.get("dialecticDynamic", True)
DIALECTIC_MAX_CHARS = CONFIG.get("dialecticMaxChars", 600)
DIALECTIC_MAX_INPUT_CHARS = CONFIG.get("dialecticMaxInputChars", 10000)

# 禁用代理的 session
HTTP_SESSION = requests.Session()
HTTP_SESSION.trust_env = False
HTTP_SESSION.headers.update({
    "Content-Type": "application/json",
    "Authorization": f"Bearer {HONCHO_API_KEY}"
})

# 创建 FastMCP 实例
mcp = FastMCP("honcho-memory",
              instructions="Honcho 记忆系统 - 用于记住用户信息、搜索记忆、获取用户画像、LLM推理查询")

# 缓存
_context_cache: dict = {}
_dialectic_cache: str = ""
_cache_lock = threading.Lock()


def get_session_id(project_path: str = None) -> str:
    """根据 sessionStrategy 获取 session ID"""
    strategy = CONFIG["sessionStrategy"]

    if strategy == "global":
        return "claude-code-main"
    elif strategy == "per-directory" and project_path:
        dir_name = Path(project_path).name
        safe_name = "".join(c if c.isalnum() or c in "-_" else "-" for c in dir_name)
        return f"claude-code-{safe_name}"
    elif strategy == "per-session":
        return "claude-code-main"
    else:
        return "claude-code-main"


def ensure_session(session_id: str):
    """确保 session 存在并配置 peers"""
    try:
        HTTP_SESSION.post(
            f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/sessions",
            json={"id": session_id},
            timeout=10
        )

        user_obs = OBSERVATION.get("user", {})
        ai_obs = OBSERVATION.get("ai", {})

        HTTP_SESSION.post(
            f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/sessions/{session_id}/peers",
            json={
                USER_PEER_ID: {
                    "observe_me": user_obs.get("observeMe", True),
                    "observe_others": user_obs.get("observeOthers", True)
                },
                AI_PEER_ID: {
                    "observe_me": ai_obs.get("observeMe", True),
                    "observe_others": ai_obs.get("observeOthers", True)
                }
            },
            timeout=10
        )
    except Exception:
        pass


def _check_dialectic_cadence() -> Optional[str]:
    """检查是否需要触发 dialectic 推理（基于 dialecticCadence）"""
    global STATE

    turn_count = STATE.get("turnCount", 0)
    last_dialectic_turn = STATE.get("lastDialecticTurn", -999)

    if turn_count - last_dialectic_turn >= DIALECTIC_CADENCE:
        return None  # 需要触发

    return None  # 不需要触发，返回 None


def _run_dialectic_async(session_id: str, query: str, reasoning_level: str):
    """异步运行 dialectic 推理"""
    global _dialectic_cache

    try:
        # 截断查询
        if len(query) > DIALECTIC_MAX_INPUT_CHARS:
            query = query[:DIALECTIC_MAX_INPUT_CHARS]

        resp = HTTP_SESSION.post(
            f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/peers/{USER_PEER_ID}/chat",
            json={
                "query": query,
                "session_id": session_id,
                "reasoning_level": reasoning_level
            },
            timeout=60
        )
        resp.raise_for_status()
        data = resp.json()

        content = data.get("content", "")
        if len(content) > DIALECTIC_MAX_CHARS:
            content = content[:DIALECTIC_MAX_CHARS] + "..."

        with _cache_lock:
            _dialectic_cache = content

    except Exception as e:
        with _cache_lock:
            _dialectic_cache = f"[Dialectic error: {str(e)}]"


# ============== MCP Tools ==============

@mcp.tool()
def honcho_profile(peer: str = "user", card: list = None) -> str:
    """获取或更新用户画像(Peer Card)。

    Args:
        peer: 查询的 peer，默认 'user'，可选 'ai' 或其他 peer ID
        card: 新的 peer card 内容（字符串列表）。不传则读取，传入则更新
    """
    try:
        peer_id = USER_PEER_ID if peer == "user" else (AI_PEER_ID if peer == "ai" else peer)

        if card is not None:
            # 更新 peer card
            resp = HTTP_SESSION.put(
                f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/peers/{peer_id}/card",
                json={"peer_card": card},
                timeout=10
            )
            resp.raise_for_status()
            return f"已更新 {peer} 的画像"
        else:
            # 读取 peer card
            resp = HTTP_SESSION.get(
                f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/peers/{peer_id}/card",
                timeout=10
            )
            resp.raise_for_status()
            data = resp.json()
            peer_card = data.get("peer_card", [])
            if peer_card:
                profile = "\n".join([f"- {item}" for item in peer_card])
                return f"{peer} 画像:\n{profile}"
            else:
                return f"{peer} 画像暂无内容"
    except Exception as e:
        return f"错误: {str(e)}"


@mcp.tool()
def honcho_search(query: str, max_tokens: int = 800, peer: str = "user") -> str:
    """语义搜索 Honcho 存储的上下文。

    返回按相关性排序的原始片段，无 LLM 综合。
    比 honcho_reasoning 更便宜更快。

    Args:
        query: 搜索内容
        max_tokens: 返回的 token 预算（默认 800，最大 2000）
        peer: 查询的 peer，默认 'user'
    """
    try:
        peer_id = USER_PEER_ID if peer == "user" else (AI_PEER_ID if peer == "ai" else peer)

        resp = HTTP_SESSION.post(
            f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/peers/{peer_id}/search",
            json={"query": query},
            timeout=30
        )
        resp.raise_for_status()
        data = resp.json()

        if isinstance(data, list) and data:
            results = []
            total_chars = 0
            max_chars = max_tokens * 4  # 粗略估算

            for item in data:
                content = item.get("content", "")
                content = "".join(c for c in content if c.isprintable() or c in "\n\t")

                if total_chars + len(content) > max_chars:
                    content = content[:max_chars - total_chars]

                results.append(f"- {content[:300]}")
                total_chars += len(content)

                if total_chars >= max_chars:
                    break

            return f"找到 {len(data)} 条相关记忆:\n" + "\n".join(results[:5])
        else:
            return "没有找到相关记忆"
    except Exception as e:
        return f"错误: {str(e)}"


@mcp.tool()
def honcho_reasoning(query: str, reasoning_level: str = None, peer: str = "user") -> str:
    """用自然语言提问，获取 Honcho LLM 综合回答。

    使用 Honcho 的 LLM（dialectic reasoning）——成本高于 honcho_search。
    可通过 reasoning_level 控制深度。

    Args:
        query: 自然语言问题
        reasoning_level: 推理深度（minimal/low/medium/high/max），不传则用配置默认值
        peer: 查询的 peer，默认 'user'
    """
    try:
        peer_id = USER_PEER_ID if peer == "user" else (AI_PEER_ID if peer == "ai" else peer)
        session_id = get_session_id()

        # 确定推理级别
        if reasoning_level and DIALECTIC_DYNAMIC:
            level = reasoning_level
        else:
            level = DIALECTIC_REASONING_LEVEL

        # 验证级别
        valid_levels = ["minimal", "low", "medium", "high", "max"]
        if level not in valid_levels:
            level = "low"

        # 截断查询
        if len(query) > DIALECTIC_MAX_INPUT_CHARS:
            query = query[:DIALECTIC_MAX_INPUT_CHARS]

        resp = HTTP_SESSION.post(
            f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/peers/{peer_id}/chat",
            json={
                "query": query,
                "session_id": session_id,
                "reasoning_level": level
            },
            timeout=60
        )
        resp.raise_for_status()
        data = resp.json()

        content = data.get("content", "无回答")
        return content
    except Exception as e:
        return f"错误: {str(e)}"


@mcp.tool()
def honcho_context(query: str = None, peer: str = "user") -> str:
    """获取完整会话上下文。

    包含 summary、peer representation、peer card、最近消息。
    无 LLM 综合，比 honcho_reasoning 便宜。

    Args:
        query: 可选的聚焦查询，过滤上下文
        peer: 查询的 peer，默认 'user'
    """
    try:
        peer_id = USER_PEER_ID if peer == "user" else (AI_PEER_ID if peer == "ai" else peer)
        session_id = get_session_id()
        ensure_session(session_id)

        params = {"peer_id": peer_id}
        if query:
            params["query"] = query

        resp = HTTP_SESSION.get(
            f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/sessions/{session_id}/context",
            params=params,
            timeout=10
        )
        resp.raise_for_status()
        data = resp.json()

        result_parts = []

        # Session summary
        summary = data.get("summary")
        if summary and isinstance(summary, dict):
            content = summary.get("content", "")
            if content:
                result_parts.append(f"## Session Summary\n{content}")

        # Peer representation
        rep = data.get("representation", "")
        if rep:
            result_parts.append(f"## User Representation\n{rep}")

        # Peer card
        card = data.get("peer_card") or data.get("card")
        if card:
            if isinstance(card, list):
                card = "\n".join([f"- {item}" for item in card])
            result_parts.append(f"## Peer Card\n{card}")

        # AI representation (if available)
        ai_rep = data.get("ai_representation", "")
        if ai_rep:
            result_parts.append(f"## AI Representation\n{ai_rep}")

        # Message count
        messages = data.get("messages", [])
        result_parts.append(f"## Stats\n当前会话共 {len(messages)} 条消息")

        if result_parts:
            return "\n\n".join(result_parts)
        else:
            return "会话暂无上下文信息"
    except Exception as e:
        return f"错误: {str(e)}"


@mcp.tool()
def honcho_conclude(conclusion: str = None, delete_id: str = None, peer: str = "user") -> str:
    """写入或删除关于 peer 的结论。

    结论是持久化的事实，构建 peer 的画像。
    必须传入 conclusion（创建）或 delete_id（删除）之一。

    Args:
        conclusion: 要持久化的事实陈述
        delete_id: 要删除的结论 ID（仅用于 PII 移除）
        peer: 目标 peer，默认 'user'
    """
    try:
        peer_id = USER_PEER_ID if peer == "user" else (AI_PEER_ID if peer == "ai" else peer)

        if delete_id:
            # 删除结论
            resp = HTTP_SESSION.delete(
                f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/conclusions/{delete_id}",
                timeout=10
            )
            resp.raise_for_status()
            return f"已删除结论: {delete_id}"

        elif conclusion:
            # 创建结论
            resp = HTTP_SESSION.post(
                f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/conclusions",
                json={
                    "conclusions": [{
                        "content": conclusion,
                        "observer_id": AI_PEER_ID,
                        "observed_id": peer_id
                    }]
                },
                timeout=10
            )
            resp.raise_for_status()
            return f"已写入结论: {conclusion}"

        else:
            return "错误: 必须传入 conclusion 或 delete_id 之一"

    except Exception as e:
        return f"错误: {str(e)}"


@mcp.tool()
def honcho_remember(content: str) -> str:
    """写入一条消息到 Honcho，让 Deriver 自动提取。

    这是正确的方式：通过 session/messages 写入，Deriver 会自动提取有价值信息。

    Args:
        content: 要记住的内容
    """
    try:
        session_id = get_session_id()
        ensure_session(session_id)

        max_chars = CONFIG.get("messageMaxChars", 25000)
        if len(content) > max_chars:
            content = content[:max_chars]

        resp = HTTP_SESSION.post(
            f"{HONCHO_API}/v3/workspaces/{WORKSPACE_ID}/sessions/{session_id}/messages",
            json={
                "messages": [{
                    "content": content,
                    "peer_id": USER_PEER_ID
                }]
            },
            timeout=10
        )
        resp.raise_for_status()
        return f"已记录: {content}"
    except Exception as e:
        return f"错误: {str(e)}"


@mcp.tool()
def honcho_recall(query: str) -> str:
    """搜索相关记忆。（honcho_search 的别名）

    Args:
        query: 搜索查询
    """
    return honcho_search(query)


@mcp.tool()
def honcho_get_context() -> str:
    """获取当前会话的上下文记忆。（honcho_context 的别名）"""
    return honcho_context()


if __name__ == "__main__":
    mcp.run()
