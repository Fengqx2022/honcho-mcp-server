#!/usr/bin/env python3
"""
Honcho Record Hook for Claude Code
在 Stop Hook 时触发，增量记录对话到 Honcho

功能对标 Hermes Agent 的 Honcho 集成:
- 消息写入 (writeFrequency: async)
- Turn 计数
- dialecticCadence 自动推理触发
- 消息过滤
"""

import json
import logging
import sys
import threading
import requests
from pathlib import Path
from datetime import datetime

# 配置文件路径
CONFIG_FILE = Path.home() / ".claude" / "honcho.json"
LOG_FILE = Path.home() / ".claude" / "honcho-hook.log"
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
    """加载状态"""
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"transcripts": {}, "turnCount": 0, "lastDialecticTurn": -999}


def save_state(state: dict):
    """保存状态"""
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Failed to save state: {e}")


# 加载配置
CONFIG = load_config()

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
logger = logging.getLogger("honcho-hook")

# HTTP Session (用于 dialectic 调用)
HTTP_SESSION = requests.Session()
HTTP_SESSION.trust_env = False
HTTP_SESSION.headers.update({
    "Content-Type": "application/json",
    "Authorization": f"Bearer {CONFIG['apiKey']}"
})

# 配置值
USER_PEER_ID = CONFIG["peerName"]
AI_PEER_ID = CONFIG["aiPeer"]
MESSAGE_MAX_CHARS = CONFIG.get("messageMaxChars", 25000)
DIALECTIC_CADENCE = CONFIG.get("dialecticCadence", 20)
DIALECTIC_REASONING_LEVEL = CONFIG.get("dialecticReasoningLevel", "low")
DIALECTIC_MAX_INPUT_CHARS = CONFIG.get("dialecticMaxInputChars", 10000)


def get_session_id(project_path: str = None) -> str:
    """根据 sessionStrategy 获取 session ID"""
    strategy = CONFIG["sessionStrategy"]

    if strategy == "global":
        return "claude-code-main"
    elif strategy == "per-directory" and project_path:
        dir_name = Path(project_path).name
        safe_name = "".join(c if c.isalnum() or c in "-_" else "-" for c in dir_name)
        return f"claude-code-{safe_name}"
    else:
        return "claude-code-main"


def should_filter_content(content: str) -> bool:
    """判断是否应该过滤此内容"""
    if not content or len(content.strip()) < 5:
        return True
    # 过滤纯工具调用
    if content.startswith("[调用工具:") and content.endswith("]"):
        return True
    return False


def extract_messages_from_lines(lines: list) -> list:
    """从 JSONL 行中提取消息"""
    messages = []

    for line in lines:
        line = line.strip()
        if not line:
            continue

        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue

        msg_type = data.get("type")

        # 用户消息
        if msg_type == "user":
            message = data.get("message", {})
            content = message.get("content")

            if isinstance(content, str):
                if not should_filter_content(content):
                    messages.append({"role": "user", "content": content})
            elif isinstance(content, list):
                texts = []
                for item in content:
                    if isinstance(item, dict):
                        if item.get("type") == "tool_result":
                            continue
                        if isinstance(item.get("content"), str):
                            texts.append(item["content"])
                if texts:
                    combined = "\n".join(texts)
                    if not should_filter_content(combined):
                        messages.append({"role": "user", "content": combined})

        # AI 回复
        elif msg_type == "assistant":
            message = data.get("message", {})
            content = message.get("content")

            if isinstance(content, str):
                if not should_filter_content(content):
                    messages.append({"role": "assistant", "content": content})
            elif isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, dict):
                        item_type = item.get("type")
                        if item_type == "text":
                            text = item.get("text", "")
                            if text and not should_filter_content(text):
                                parts.append(text)
                if parts:
                    messages.append({"role": "assistant", "content": "\n".join(parts)})

    return messages


def read_hook_input():
    """读取 Hook 输入"""
    try:
        input_data = sys.stdin.read()
        return json.loads(input_data) if input_data else {}
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse hook input: {e}")
        return {}


def normalize_transcript_path(path: str) -> str:
    """标准化 transcript 路径"""
    import re
    path = path.replace("\\", "/")
    match = re.search(r"/([a-f0-9-]+)\.jsonl$", path)
    if match:
        return match.group(1)
    return path


def write_messages_via_api(session_id: str, messages: list):
    """通过 API 写入消息"""
    try:
        honcho_messages = []
        for msg in messages:
            content = msg["content"]
            if len(content) > MESSAGE_MAX_CHARS:
                content = content[:MESSAGE_MAX_CHARS]
            peer_id = USER_PEER_ID if msg["role"] == "user" else AI_PEER_ID
            honcho_messages.append({"content": content, "peer_id": peer_id})

        # 确保 session 存在
        HTTP_SESSION.post(
            f"{CONFIG['baseUrl']}/v3/workspaces/{CONFIG['workspace']}/sessions",
            json={"id": session_id},
            timeout=10
        )

        # 添加 peers
        obs = CONFIG.get("observation", {})
        user_obs = obs.get("user", {})
        ai_obs = obs.get("ai", {})

        HTTP_SESSION.post(
            f"{CONFIG['baseUrl']}/v3/workspaces/{CONFIG['workspace']}/sessions/{session_id}/peers",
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

        # 分批写入
        BATCH_SIZE = 100
        for i in range(0, len(honcho_messages), BATCH_SIZE):
            batch = honcho_messages[i:i + BATCH_SIZE]
            resp = HTTP_SESSION.post(
                f"{CONFIG['baseUrl']}/v3/workspaces/{CONFIG['workspace']}/sessions/{session_id}/messages",
                json={"messages": batch},
                timeout=30
            )
            resp.raise_for_status()
            logger.info(f"Wrote batch {i // BATCH_SIZE + 1}: {len(batch)} messages")

        logger.info(f"Successfully wrote {len(honcho_messages)} messages")
        return True
    except Exception as e:
        logger.error(f"Failed to write messages: {e}")
        return False


def trigger_dialectic_async(session_id: str, query: str):
    """异步触发 dialectic 推理"""
    def _run():
        try:
            if len(query) > DIALECTIC_MAX_INPUT_CHARS:
                query = query[:DIALECTIC_MAX_INPUT_CHARS]

            resp = HTTP_SESSION.post(
                f"{CONFIG['baseUrl']}/v3/workspaces/{CONFIG['workspace']}/peers/{USER_PEER_ID}/chat",
                json={
                    "query": query,
                    "session_id": session_id,
                    "reasoning_level": DIALECTIC_REASONING_LEVEL
                },
                timeout=60
            )
            resp.raise_for_status()
            logger.info(f"Dialectic triggered successfully for session {session_id}")
        except Exception as e:
            logger.warning(f"Dialectic trigger failed: {e}")

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()


def main():
    """主函数"""
    hook_input = read_hook_input()

    transcript_path = hook_input.get("transcript_path")
    if not transcript_path:
        logger.error("No transcript_path in hook input")
        return

    logger.info(f"Processing transcript: {transcript_path}")

    # 获取 session ID
    project_path = hook_input.get("cwd") or transcript_path
    session_id = get_session_id(project_path)
    logger.info(f"Using session: {session_id}")

    # 加载状态
    state = load_state()

    # 读取新消息
    transcript_key = normalize_transcript_path(transcript_path)
    last_line = state.get("transcripts", {}).get(transcript_key, 0)

    try:
        with open(transcript_path, "r", encoding="utf-8") as f:
            all_lines = f.readlines()
    except FileNotFoundError:
        logger.error(f"Transcript not found: {transcript_path}")
        return

    total_lines = len(all_lines)
    new_lines = all_lines[last_line:]

    if not new_lines:
        logger.info(f"No new lines (last={last_line}, total={total_lines})")
        return

    # 提取消息
    messages = extract_messages_from_lines(new_lines)

    if not messages:
        # 更新行数但没有消息
        state["transcripts"][transcript_key] = total_lines
        save_state(state)
        return

    logger.info(f"Extracted {len(messages)} new messages")

    # 写入消息
    if write_messages_via_api(session_id, messages):
        # 更新状态
        state["transcripts"][transcript_key] = total_lines

        # 更新 turn 计数（每轮用户+AI = 1 turn）
        user_msgs = sum(1 for m in messages if m["role"] == "user")
        state["turnCount"] = state.get("turnCount", 0) + user_msgs

        # 检查是否需要触发 dialectic
        turn_count = state["turnCount"]
        last_dialectic = state.get("lastDialecticTurn", -999)

        if turn_count - last_dialectic >= DIALECTIC_CADENCE:
            logger.info(f"Triggering dialectic (turn {turn_count}, last {last_dialectic})")
            state["lastDialecticTurn"] = turn_count
            # 异步触发 dialectic
            trigger_dialectic_async(session_id, "What should I know about this user based on recent conversation?")

        save_state(state)
        logger.info(f"State updated: turn={turn_count}, last_dialectic={state.get('lastDialecticTurn')}")
    else:
        logger.error("Failed to write messages, state not updated")


if __name__ == "__main__":
    main()
