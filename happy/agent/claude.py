"""Claude as the brain, through the person's own Claude Code login, with their MCP servers and connectors."""

import asyncio
import base64
import json
import logging
import os
import shutil
import time

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, PermissionResultAllow,
                              PermissionResultDeny, ResultMessage, StreamEvent, SystemMessage, ToolResultBlock,
                              ToolUseBlock, UserMessage, create_sdk_mcp_server, query, tool as sdk_tool)

from happy import history, paths, tools
from happy.agent import Act, Acted, Backend, Problem, Text
from happy.agent.prompt import stamped, system_prompt
from happy.integrations import discovered
from happy.tools import Image

log = logging.getLogger("happy.agent")

FORGET_AFTER = 15 * 60
# EVERY STEP READS THE WHOLE CONVERSATION AGAIN, SCREENSHOTS AND PAGES INCLUDED. PAST THIS MANY TOKENS THE NEXT REQUEST STARTS A
# FRESH ONE THAT IS HANDED THE LAST FEW EXCHANGES IN WORDS. THE PROMPT AND TOOLS ALONE ARE ABOUT 18,000.
FULL = 40_000
CARRIED = 6
# HOW LONG THE END OF A REPLY CUT OFF MIDWAY IS WAITED FOR, BEFORE THE CONVERSATION IS OPENED AFRESH WITHOUT IT.
LEFTOVER_WAIT = 5.0
# THE SMALL MODEL THAT ANSWERS A YES OR NO ON THE SIDE.
QUICK = "haiku"
SESSION = paths.HOME / "claude-session.json"
# ToolSearch LETS CLAUDE CODE LIST CONNECTORS' TOOLS BY NAME AND LOAD ONE WHEN IT IS NEEDED; WITHOUT IT EVERY ONE IS WRITTEN OUT IN FULL.
BUILT_IN = ["ToolSearch", "WebSearch", "WebFetch", "Read", "Glob", "Grep"]
NEVER = {"Bash", "Write", "Edit", "MultiEdit", "NotebookEdit", "KillShell", "BashOutput"}
LABELS = {"ToolSearch": ("Finding the right tool", ""), "WebSearch": ("Searching the web", "Searching the web."), "WebFetch": ("Reading a page", ""),
          "Read": ("Reading a file", ""), "Glob": ("Looking for files", ""), "Grep": ("Searching files", "")}
SPOKEN = {"whatsapp": "Checking WhatsApp.", "gmail": "Checking your mail.", "calendar": "Checking your calendar.",
          "drive": "Looking in your Drive.", "slack": "Checking Slack.", "linear": "Checking Linear."}


GUIDE = """

The 'happy' tools work this computer. Other connected services are yours to use too."""


def describe(name):
    """A label and a lead-in for a tool Claude Code runs itself."""
    if name in LABELS:
        return LABELS[name]
    parts = name.split("__")
    server = parts[1] if len(parts) > 2 else name
    action = parts[-1].replace("_", " ")
    shown = server.replace("claude_ai_", "").replace("_", " ").title()
    say = next((line for key, line in SPOKEN.items() if key in server.lower()), "")
    return f"{shown}: {action}", say


def available():
    return bool(shutil.which("claude"))


def carried():
    """The last few exchanges in words, with what the latest one's tools said, so "send it to her" still means something."""
    turns = [turn for turn in history.recent(limit=CARRIED + 2) if turn["reply"] and time.time() - turn["at"] < FORGET_AFTER][:CARRIED][::-1]
    if not turns:
        return ""
    lines = []
    for turn in turns:
        if turn["request"] and not turn["unasked"]:
            lines.append(f"They said: {turn['request'][:600]}")
        else:
            lines.append(f"Without being asked{' (' + turn['request'][:600] + ')' if turn['request'] else ''}:")
        if turn is turns[-1]:
            lines += [f"  {step['label']}: {' '.join(str(step.get('result') or '').split())[:500]}" for step in turn["steps"][-6:]]
        lines.append(f"You said: {turn['reply'][:800]}")
    return "(Earlier in this conversation, for reference:\n" + "\n".join(lines) + ")\n\n"


class Claude(Backend):
    sees = True

    def __init__(self, cfg, extra_servers=None):
        self.cfg = cfg
        from happy.agent.health import claude_model

        self.model = claude_model(cfg.get("brain.model"))
        self.name = f"Claude ({self.model})"
        self.extra_servers = extra_servers or {}
        self.client = None
        self.emit = lambda event: None
        self.last = 0.0
        self.resuming = None
        # HOW MANY TOKENS THE CONVERSATION HELD AT ITS LATEST STEP.
        self.held = 0
        saved = self.saved()
        if saved and time.time() - saved["at"] < FORGET_AFTER:
            self.resuming, self.last, self.held = saved["id"], saved["at"], saved.get("held", 0)
        self.running = {}
        # A REPLY WAS CUT OFF BEFORE ITS END ARRIVED, AND THAT END IS STILL TO BE READ.
        self.unread = False

    def wrap(self, registered):
        async def handler(args):
            refused = registered.refuse(args)
            if refused:
                self.emit(Acted(registered.name, refused, False))
                return {"content": [{"type": "text", "text": refused}], "is_error": True}
            self.emit(Act(registered.name, args, registered.show(args), registered.say))
            result = await tools.call(registered.name, args)
            if isinstance(result, Image):
                self.emit(Acted(registered.name, result.note))
                content = [{"type": "image", "data": base64.b64encode(result.png).decode(), "mimeType": result.mime}]
                if result.note:
                    content.append({"type": "text", "text": result.note})
                return {"content": content}
            text = str(result)
            self.emit(Acted(registered.name, text, not text.startswith("Error")))
            return {"content": [{"type": "text", "text": text}], "is_error": text.startswith("Error")}

        return sdk_tool(registered.name, registered.description, registered.schema)(handler)

    def options(self):
        own = create_sdk_mcp_server("happy", tools=[self.wrap(t) for t in tools.available(local=False)])
        # HAPPY'S OWN TOOLS ARE ALWAYS AT HAND, NEVER BEHIND THE SEARCH.
        servers = {"happy": {**own, "alwaysLoad": True}}
        known = discovered.claude_code()
        for name, spec in self.extra_servers.items():
            if name in known or spec.get("codex_only"):
                continue
            if spec.get("url"):
                servers[name] = {"type": "http", "url": spec["url"], **({"headers": spec["headers"]} if spec.get("headers") else {})}
            else:
                servers[name] = {"type": "stdio", "command": spec["command"], "args": spec.get("args") or [],
                                 "env": spec.get("env") or {}}
        return ClaudeAgentOptions(
            system_prompt=system_prompt(self.cfg) + GUIDE,
            mcp_servers=servers,
            tools=BUILT_IN,
            can_use_tool=self.permit,
            setting_sources=["user"],
            include_partial_messages=True,
            model=self.model,
            effort=self.cfg.get("brain.effort") or "low",
            cwd=os.path.expanduser("~"),
            cli_path=shutil.which("claude"),
            resume=self.resuming,
            # THE SDK'S OWN LIMIT IS 1 MB A MESSAGE, WHICH ONE SCREENSHOT CAN PASS.
            max_buffer_size=32 * 1024 * 1024,
        )

    @staticmethod
    def saved():
        """The last conversation's session, so a restart within a few minutes carries on from it."""
        try:
            return json.loads(SESSION.read_text())
        except (OSError, ValueError):
            return None

    def keep(self, session):
        if session:
            SESSION.parent.mkdir(parents=True, exist_ok=True)
            SESSION.write_text(json.dumps({"id": session, "at": time.time(), "held": self.held}))

    async def permit(self, name, args, context):
        if name in NEVER:
            return PermissionResultDeny(message="Happy does not change files or run commands itself; hand coding work off instead.")
        return PermissionResultAllow()

    async def start(self):
        if self.client is None:
            self.client = ClaudeSDKClient(options=self.options())
            await self.client.connect()

    async def reset(self):
        self.unread = False
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None

    async def refresh(self):
        # A SYSTEM PROMPT IS FIXED FOR A SESSION, SO THE SAME CONVERSATION IS RESUMED UNDER THE NEW ONE.
        saved = self.saved()
        self.resuming = saved["id"] if saved and time.time() - saved["at"] < FORGET_AFTER else None
        await self.reset()

    async def close(self):
        await self.reset()

    async def aside(self, instructions, text):
        said = []
        try:
            async for message in query(prompt=text, options=ClaudeAgentOptions(
                    system_prompt=instructions, tools=[], setting_sources=[], strict_mcp_config=True, model=QUICK, max_turns=1,
                    cwd=os.path.expanduser("~"), cli_path=shutil.which("claude"), extra_args={"no-session-persistence": None})):
                if isinstance(message, AssistantMessage):
                    said += [block.text for block in message.content if hasattr(block, "text")]
                elif isinstance(message, ResultMessage) and message.is_error:
                    return ""
        except Exception as error:
            log.warning("a question on the side went unanswered: %s", error)
            return ""
        return "".join(said)

    async def leftover(self):
        """Reads the end of a reply that was cut off, so the next request is answered with its own reply and not that
        end. If it does not come, the conversation is opened afresh where it was."""
        try:
            async with asyncio.timeout(LEFTOVER_WAIT):
                async for message in self.client.receive_response():
                    if isinstance(message, ResultMessage):
                        self.keep(message.session_id)
            self.unread = False
        except Exception as error:
            log.info("the end of a reply that was cut off never came (%s); opening the conversation again", type(error).__name__)
            saved = self.saved()
            await self.reset()
            self.resuming = saved["id"] if saved else None

    async def interrupt(self):
        if self.client is not None:
            try:
                await self.client.interrupt()
            except Exception:
                pass

    async def turn(self, text, emit):
        if time.time() - self.last > FORGET_AFTER:
            await self.reset()
            self.resuming, self.held = None, 0
        elif self.held > FULL:
            log.info("the conversation held %d tokens; carrying on in a fresh one", self.held)
            await self.reset()
            self.resuming, self.held = None, 0
            text = f"{await asyncio.to_thread(carried)}{text}"
        self.last = time.time()
        await self.start()
        if self.unread:
            await self.leftover()
            await self.start()
        self.emit = emit
        said, streamed = [], False
        self.unread = True
        await self.client.query(stamped(text))
        async for message in self.client.receive_response():
            if isinstance(message, StreamEvent):
                event = message.event
                if event.get("type") == "content_block_start" and event.get("content_block", {}).get("type") == "text" and said:
                    # THE SPACE GOES IN THE REPLY AS WELL AS ON SCREEN, SO TWO PARTS OF IT NEVER RUN TOGETHER.
                    said.append(" ")
                    emit(Text(" "))
                if event.get("type") == "content_block_delta" and event.get("delta", {}).get("type") == "text_delta":
                    streamed = True
                    said.append(event["delta"]["text"])
                    emit(Text(event["delta"]["text"]))
            elif isinstance(message, AssistantMessage):
                if message.usage and not message.parent_tool_use_id:
                    self.held = sum(message.usage.get(part) or 0 for part in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
                for block in message.content:
                    if isinstance(block, ToolUseBlock) and not block.name.startswith("mcp__happy__"):
                        label, say = describe(block.name)
                        self.running[block.id] = block.name
                        emit(Act(block.name, block.input, label, say))
                    elif hasattr(block, "text") and not streamed and block.text:
                        said.append(block.text)
                        emit(Text(block.text))
            elif isinstance(message, UserMessage) and isinstance(message.content, list):
                for block in message.content:
                    if isinstance(block, ToolResultBlock) and block.tool_use_id in self.running:
                        content = block.content if isinstance(block.content, str) else " ".join(
                            part.get("text", "") for part in block.content or [] if isinstance(part, dict))
                        emit(Acted(self.running.pop(block.tool_use_id), content or "", not block.is_error))
            elif isinstance(message, SystemMessage) and message.subtype == "init":
                from happy.integrations import status

                status.claude_servers = {s.get("name"): s.get("status") for s in message.data.get("mcp_servers", [])}
            elif isinstance(message, ResultMessage):
                self.keep(message.session_id)
                if message.is_error and not said:
                    emit(Problem(str(message.result or message.subtype)))
        self.unread = False
        self.emit = lambda event: None
        return "".join(said)
