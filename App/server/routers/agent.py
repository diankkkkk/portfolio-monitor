"""Genie One chat: proxy to the Genie One API.

Genie One answers from the Genie spaces, metric views and tables the caller is granted,
so the app does not pin a single Genie space. Requests run on behalf of the signed-in
user (Databricks Apps user authorization, `genie` scope) so answers respect that user's
Unity Catalog permissions. Local dev falls back to the SDK / CLI identity.

Event contract to the browser (SSE `data:` JSON with `__event__`):
  conversation  {conversation_id, response_id?} -> keep for follow-ups; response_id recovers a dropped stream
  status        {content}                    -> Genie One progress (commentary)
  tool_call     {id, tool, args}             -> Genie One started a step (search, SQL, ...)
  tool_result   {id, tool, result_preview}   -> that step finished
  answer        {content}                    -> full final answer markdown (replace, not append)
  error         {message, keep_conversation?} -> plain wording only; the detail goes to the app log

History (same user token, so each person sees only their own Genie One conversations):
  GET    /api/agent/conversations            -> {conversations: [{id, title, updated_at}], next_page_token}
  GET    /api/agent/conversations/{id}       -> {conversation_id, messages} in the shape the chat renders.
         Where the app's user token may read only Genie One's responses (not the conversation items),
         each turn comes back as the answer and its steps, and the question is marked `unavailable`.
  GET    /api/agent/conversations/{id}/responses/{response_id}
                                             -> {status, answer?, message?}. Genie One keeps answering when the
         browser disconnects (page reload, dropped connection); the chat polls this until status is not in_progress.
Nothing is stored by the app: the list and the messages are read from Genie One on request.
"""

import asyncio
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from services.data_service import _host, _token, _warehouse_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent", tags=["genie"])

# Public Beta API first; the workspace-internal route the Databricks CLI uses is the fallback
# for workspaces where the Genie One API preview is not switched on yet. The route that answers
# is written to the app log ("Genie One served by ...").
GENIE_ONE_PATHS = ("/api/2.0/genie/one/responses", "/api/2.0/data-rooms/tools/onechat/responses")
# Conversation history lives beside each responses route, in the same order of preference.
HISTORY_PATHS = ("/api/2.0/genie/one/conversations", "/api/2.0/data-rooms/tools/onechat/conversations")
HISTORY_TIMEOUT = httpx.Timeout(20.0)
HISTORY_PAGE_SIZE = 30
ITEMS_PAGE_SIZE = 100  # upstream maximum
ITEMS_MAX_PAGES = 10
RESPONSE_FETCHES = 4  # turns read at the same time when a conversation is rebuilt from its responses
CONVERSATION_ID = r"^[\w-]{1,128}$"
# The chat adds the page the question was asked from to the first question; do not show it back.
PAGE_CONTEXT = re.compile(r"\n\n\(Asked from [^\n]*Ironshore Portfolio Monitor app[^\n]*\)\s*$")
# read = longest silence allowed between upstream events before the chat gives up.
READ_TIMEOUT_SECONDS = 120.0
STREAM_TIMEOUT = httpx.Timeout(connect=15.0, read=READ_TIMEOUT_SECONDS, write=30.0, pool=15.0)
PREVIEW_CHARS = 600
# Genie One can be silent while SQL runs; idle SSE connections get cut by the Apps proxy
# (browser sees ERR_INCOMPLETE_CHUNKED_ENCODING), so send an SSE comment while waiting.
HEARTBEAT_SECONDS = 15

# Everything the chat may show when Genie One fails. Upstream bodies, exception names and
# stack traces are logged, never sent to the browser.
MSG_UNAVAILABLE = "Genie One could not answer right now. Ask again in a moment."
MSG_BUSY = "Genie One is still answering the previous question in this conversation. Wait for it to finish, then ask again."
MSG_CONSENT = ("Your app session was authorized before Genie One access was added. "
               "Sign out of the app (or clear cookies for databricksapps.com), reopen it "
               "and accept the consent prompt for Genie.")
MSG_ACCESS = "Genie One could not confirm your access. Reload the app and ask again."
MSG_RATE_LIMIT = "Genie One is busy. Ask again in a moment."
MSG_INCOMPLETE = "Genie One could not finish this answer. Ask again, or try a narrower question."
MSG_TIMEOUT = "Genie One did not respond in time. Ask again, or try a narrower question."
MSG_HISTORY = "Earlier conversations could not be loaded right now. Try again in a moment."
MSG_GONE = "This conversation is no longer available."
MSG_UNFINISHED = "_Genie One did not finish this answer._"
MSG_TRUNCATED = "_This conversation is long. Its most recent turns are not shown here; open it in Genie One to see them._"


def _upstream_message(status: int, detail: str) -> str:
    """Plain wording for an upstream HTTP error; `detail` is only inspected, never returned."""
    if status == 409:
        return MSG_BUSY
    if status == 403 and "scope" in detail.lower():
        return MSG_CONSENT
    if status in (401, 403):
        return MSG_ACCESS
    if status == 429:
        return MSG_RATE_LIMIT
    return MSG_UNAVAILABLE


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=20000)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID)


def _event(kind: str, **values) -> str:
    return "data: " + json.dumps({"__event__": kind, **values}) + "\n\n"


def _scopes(token: str) -> str:
    """Scope claim of a JWT access token, for diagnostics only (never logs the token)."""
    try:
        import base64
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return str(claims.get("scope") or claims.get("scp") or "?")
    except Exception:
        return "unreadable"


async def _user_token(request: Request) -> str:
    """Signed-in user's token in Databricks Apps; local dev uses the developer's identity."""
    forwarded = request.headers.get("x-forwarded-access-token")
    if forwarded:
        logger.info("Genie One user token scopes: %s", _scopes(forwarded))
        return forwarded
    if os.getenv("DATABRICKS_APP_NAME"):
        # Never silently answer with the app service principal's grants.
        raise HTTPException(401, "User authorization is required for Genie One. Reopen the app and accept the consent prompt.")
    return await asyncio.to_thread(_token)


def _body(path: str, req: ChatRequest) -> dict:
    if path.startswith("/api/2.0/genie/one"):
        body: dict = {"input": req.question}
        if req.conversation_id:
            body["conversation_id"] = req.conversation_id
    else:
        body = {"input": [{"type": "message", "role": "user",
                           "content": [{"type": "input_text", "text": req.question}]}],
                "enable_viz": False, "source": "databricks_app"}
        if req.conversation_id:
            body["conversationId"] = req.conversation_id
    if _warehouse_id():
        body["warehouse_id"] = _warehouse_id()
    return body


# The public Genie One API cites sources as in-page anchors, `[title](#source-<id>-<n>)`, and appends a
# footer of `<a id="source-<id>-<n>"></a>` + `**Source n: title**` + `ASSET_TYPE: identifier` blocks.
# Query results are cited as the bare words "Query Result". In the app those anchors reopen the app,
# so they become workspace links and the footer is dropped. The internal route already sends URLs.
SOURCE_LINK = re.compile(r"[ \t]*\[([^\]\n]+)\]\(#source-[\w-]*?-(\d+)\)")
SOURCE_FOOTER = re.compile(r'\s*<a id="source-[\w-]*"></a>[\s\S]*$')
SOURCE_ENTRY = re.compile(r'<a id="source-[\w-]*?-(\d+)"></a>\s*\*\*Source \d+:[^\n]*\*\*\s*\n\s*([A-Z\\_]+): *(\S+)')
QUERY_RESULT = re.compile(r"(?<![\[\w])Query Result(?![\]\w])")


def _asset_url(asset_type: str, identifier: str) -> str | None:
    """Workspace page of a cited asset, or None when it has no page the app can link to."""
    base = "https://" + _host()
    parts = identifier.split(".")
    if asset_type == "GENIE_SPACE":
        return f"{base}/genie/rooms/{identifier}"
    if asset_type in ("TABLE", "VIEW", "METRIC_VIEW", "MATERIALIZED_VIEW", "STREAMING_TABLE") and len(parts) == 3:
        return f"{base}/explore/data/" + "/".join(parts)
    if asset_type == "DASHBOARD":
        return f"{base}/sql/dashboardsv3/{identifier}/published"
    return None


def _cite(text: str, annotations: list[dict], conversation_id: str | None) -> str:
    """Public-API citations -> absolute workspace links; unresolvable citations and the footer are removed."""
    if "#source-" not in text and "Query Result" not in text:
        return text
    sources: dict[str, tuple[str, str]] = {
        index: (kind.replace("\\", ""), ident.replace("\\", "")) for index, kind, ident in SOURCE_ENTRY.findall(text)}
    for a in annotations:
        if a.get("asset_type") and a.get("identifier") and a.get("index") is not None:
            sources[str(a["index"])] = (a["asset_type"], a["identifier"])

    def link(match: re.Match) -> str:
        url = _asset_url(*sources[match.group(2)]) if match.group(2) in sources else None
        return f" [{match.group(1)}]({url})" if url else ""

    text = SOURCE_LINK.sub(link, SOURCE_FOOTER.sub("", text))
    if _host() and conversation_id:
        thread = f"https://{_host()}/one/chat/threads/{conversation_id}#embed-query"
        text = QUERY_RESULT.sub(f"[Query Result]({thread})", text)
    else:
        text = re.sub(r"[ \t]*" + QUERY_RESULT.pattern, "", text)
    return text.strip()


def _text(item: dict, conversation_id: str | None = None) -> str:
    parts = [part for part in item.get("content") or [] if part.get("type") == "output_text"]
    return "\n\n".join(
        _cite(part.get("text", ""), part.get("annotations") or [], conversation_id) for part in parts
    ).strip()


def _is_final(item: dict) -> bool:
    return item.get("phase") == "final_answer" or (item.get("metadata") or {}).get("ui_type") == "FINAL_RESPONSE"


def _output(item: dict) -> tuple[str, bool]:
    """Return (preview text, in_progress) for a function_call_output item."""
    raw = item.get("output")
    parsed = raw
    if isinstance(raw, str) and raw.lstrip().startswith("{"):
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = raw
    if isinstance(parsed, dict):
        return json.dumps(parsed)[:PREVIEW_CHARS], parsed.get("status") == "in_progress"
    return str(raw or "")[:PREVIEW_CHARS], False


def _tool_args(item: dict) -> dict:
    try:
        args = json.loads(item.get("arguments") or "{}")
    except (ValueError, TypeError):  # not JSON, or already an object
        args = item.get("arguments")
    return args if isinstance(args, dict) else {"value": args}


async def _sse_json(response: httpx.Response) -> AsyncIterator[dict]:
    """Yield JSON payloads from an SSE (or newline-delimited JSON) stream."""
    async for line in response.aiter_lines():
        line = line.strip()
        if line.startswith("data:"):
            line = line[5:].strip()
        if not line or line == "[DONE]" or not line.startswith("{"):
            continue
        try:
            yield json.loads(line)
        except ValueError:
            logger.debug("Skipping non-JSON Genie One line: %s", line[:200])


async def _stream(req: ChatRequest, token: str) -> AsyncIterator[str]:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "Accept": "text/event-stream"}
    calls: dict[str, str] = {}
    finished: set[str] = set()
    answer = ""
    last_message = ""
    conversation_id = req.conversation_id
    try:
        async with httpx.AsyncClient(base_url="https://" + _host(), headers=headers,
                                     timeout=STREAM_TIMEOUT) as client:
            for index, path in enumerate(GENIE_ONE_PATHS):
                async with client.stream("POST", path, json=_body(path, req)) as response:
                    if response.status_code in (403, 404) and index + 1 < len(GENIE_ONE_PATHS):
                        logger.info("Genie One %s returned %s; trying %s", path, response.status_code,
                                    GENIE_ONE_PATHS[index + 1])
                        continue
                    if response.status_code >= 400:
                        detail = (await response.aread()).decode(errors="replace")[:500]
                        logger.warning("Genie One %s returned %s: %s", path, response.status_code, detail)
                        # Busy or rate limited: the conversation is intact, so the chat keeps its id.
                        yield _event("error", message=_upstream_message(response.status_code, detail),
                                     keep_conversation=response.status_code in (409, 429))
                        break
                    logger.info("Genie One served by %s", path)

                    async for event in _sse_json(response):
                        kind = event.get("type", "")
                        if kind == "response.created":
                            created = event.get("response") or event
                            if created.get("conversation_id"):
                                conversation_id = created["conversation_id"]
                                yield _event("conversation", conversation_id=conversation_id,
                                             **({"response_id": created["id"]} if created.get("id") else {}))
                        elif kind.startswith("response.output_item."):
                            item = event.get("item") or {}
                            item_type = item.get("type")
                            if item_type == "function_call":
                                call_id = item.get("call_id") or item.get("id", "")
                                if call_id in calls:  # .added and .done both carry the call
                                    continue
                                calls[call_id] = item.get("name", "genie_one")
                                yield _event("tool_call", id=call_id, tool=calls[call_id], args=_tool_args(item))
                            elif item_type == "function_call_output":
                                call_id = item.get("call_id", "")
                                preview, in_progress = _output(item)
                                # SQL outputs arrive twice: "in_progress" then the result.
                                if in_progress or call_id in finished:
                                    continue
                                finished.add(call_id)
                                yield _event("tool_result", id=call_id, tool=calls.get(call_id, "genie_one"),
                                             result_preview=preview)
                            elif item_type == "message":
                                text = _text(item, conversation_id)
                                if not text:
                                    continue
                                last_message = text
                                if _is_final(item):
                                    answer = text
                                    yield _event("answer", content=text)
                                else:
                                    yield _event("status", content=text)
                        elif kind == "error":
                            # Genie One reports some failures inside an HTTP 200 stream, for example a
                            # question sent while the previous one in the conversation is still running.
                            busy = event.get("code") == "conflict"
                            logger.warning("Genie One error event: %s", str(event)[:500])
                            yield _event("error", message=MSG_BUSY if busy else MSG_UNAVAILABLE,
                                         keep_conversation=busy)
                            break
                        elif kind in ("response.failed", "response.incomplete"):
                            error = (event.get("response") or event).get("error") or {}
                            logger.warning("Genie One %s: %s", kind, str(error)[:500])
                            yield _event("error", message=MSG_INCOMPLETE)
                            break
                        elif kind in ("response.completed", "response.done"):
                            if not answer:
                                final = [o for o in (event.get("response") or {}).get("output", [])
                                         if o.get("type") == "message" and _is_final(o)]
                                fallback = _text(final[-1], conversation_id) if final else last_message
                                if fallback:
                                    answer = fallback
                                    yield _event("answer", content=fallback)
                    break
    except httpx.TimeoutException:
        logger.warning("Genie One timed out (read timeout %.0f s)", READ_TIMEOUT_SECONDS)
        yield _event("error", message=MSG_TIMEOUT)
    except Exception:  # the chat gets plain wording; the reason and stack trace go to the log
        logger.exception("Genie One proxy failed")
        yield _event("error", message=MSG_UNAVAILABLE)
    yield "data: [DONE]\n\n"


async def _with_heartbeat(chunks: AsyncIterator[str]) -> AsyncIterator[str]:
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def pump() -> None:
        try:
            async for chunk in chunks:
                await queue.put(chunk)
        finally:
            await queue.put(None)

    task = asyncio.create_task(pump())
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if chunk is None:
                break
            yield chunk
    finally:
        task.cancel()


async def _configured_token(request: Request) -> str:
    token = await _user_token(request)
    if not token or not _host():
        raise HTTPException(503, "Genie One is not configured in this deployment.")
    return token


async def _history(token: str, suffix: str = "", params: Callable[[bool], dict] | None = None) -> dict:
    """GET from the Genie One conversations API. `params(public)` builds the query for the route tried:
    the public API pages with page_size/page_token, the workspace route with limit/after."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(base_url="https://" + _host(), headers=headers,
                                     timeout=HISTORY_TIMEOUT) as client:
            for index, base in enumerate(HISTORY_PATHS):
                response = await client.get(base + suffix, params=params(index == 0) if params else None)
                if response.status_code in (403, 404) and index + 1 < len(HISTORY_PATHS):
                    continue
                if response.status_code == 404:
                    raise HTTPException(404, MSG_GONE)
                if response.status_code >= 400:
                    logger.warning("Genie One %s%s returned %s: %s", base, suffix,
                                   response.status_code, response.text[:500])
                    if response.status_code in (401, 403):
                        raise HTTPException(403, _upstream_message(response.status_code, response.text))
                    raise HTTPException(502, MSG_HISTORY)
                return response.json()
    except (httpx.HTTPError, ValueError):  # ValueError: a body that is not JSON
        logger.exception("Genie One history request failed")
        raise HTTPException(502, MSG_HISTORY) from None
    raise HTTPException(502, MSG_HISTORY)


def _iso(value) -> str | None:
    """RFC 3339 timestamp from either API shape (epoch milliseconds or an RFC 3339 string)."""
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    return value if isinstance(value, str) and value else None


def _input_text(item: dict) -> str:
    parts = [part.get("text", "") for part in item.get("content") or [] if part.get("type") == "input_text"]
    return PAGE_CONTEXT.sub("", "\n\n".join(parts)).strip()


def _messages(items: list[dict], conversation_id: str | None = None) -> list[dict]:
    """Conversation items -> the chat's messages: each question, then its answer with the steps behind it.

    Mirrors the live stream: progress commentary is not an answer, and when a turn has no message
    marked final, its last assistant message is used.
    """
    messages: list[dict] = []
    steps: list[dict] = []
    fallback = ""

    def close_turn() -> None:
        """Answer the open question, if the turn ended without a final message."""
        nonlocal steps, fallback
        if messages and messages[-1]["role"] == "user":
            # `unfinished`: the chat drops this stand-in when it resumes an answer that is still running.
            messages.append({"role": "assistant", "content": fallback or MSG_UNFINISHED, "unfinished": True,
                             **({"toolEvents": steps} if steps else {})})
        steps, fallback = [], ""

    for item in items:
        kind = item.get("type")
        if kind == "function_call":
            steps.append({"id": item.get("call_id") or item.get("id", ""), "tool": item.get("name", "genie_one"),
                          "status": "done", "args": _tool_args(item)})
        elif kind == "message" and item.get("role") == "user":
            close_turn()
            text = _input_text(item)
            messages.append({"role": "user", "content": text, **({} if text else {"unavailable": True})})
        elif kind == "message" and item.get("role") == "assistant":
            text = _text(item, conversation_id)
            if text and _is_final(item):
                messages.append({"role": "assistant", "content": text, **({"toolEvents": steps} if steps else {})})
                steps, fallback = [], ""
            elif text:
                fallback = text
    close_turn()
    return messages


@router.get("/conversations")
async def list_conversations(request: Request, response: Response,
                             page_token: str | None = Query(default=None, max_length=512)):
    """The signed-in user's Genie One conversations, most recent first."""
    response.headers["Cache-Control"] = "no-store"  # conversation titles stay out of the browser's disk cache
    token = await _configured_token(request)
    payload = await _history(token, params=lambda public: {
        "page_size": HISTORY_PAGE_SIZE, **({"page_token": page_token} if page_token else {})})
    conversations = [
        {"id": c.get("conversation_id") or c.get("id"),
         "title": (c.get("title") or "").strip() or "Untitled conversation",
         "updated_at": _iso(c.get("update_time") or c.get("modified_at") or c.get("create_time") or c.get("created_at"))}
        for c in payload.get("conversations") or []
        # Chats held inside one Genie space are listed too, but their messages are not served here.
        if not str(c.get("agent_type", "")).endswith("GENIE_SPACE_CHAT")
    ]
    return {"conversations": [c for c in conversations if c["id"]],
            "next_page_token": payload.get("next_page_token") or None}


async def _list_all(token: str, suffix: str) -> tuple[list[dict], bool]:
    """Every entry of a paged Genie One list, oldest first. The flag is True when it was cut at ITEMS_MAX_PAGES."""
    data: list[dict] = []
    page_token = after = None
    for _ in range(ITEMS_MAX_PAGES):
        page = await _history(token, suffix, lambda public: (
            {"page_size": ITEMS_PAGE_SIZE, **({"page_token": page_token} if page_token else {})} if public
            else {"limit": ITEMS_PAGE_SIZE, "order": "asc", **({"after": after} if after else {})}))
        data.extend(page.get("data") or [])
        page_token = page.get("next_page_token") or None
        after = page.get("last_id") if page.get("has_more") else None
        if not (page_token or after):
            return data, False
    return data, True


async def _items_from_responses(token: str, conversation_id: str) -> tuple[list[dict], bool]:
    """A conversation rebuilt from its responses, one per turn: Genie One's steps and answer.

    A response does not carry the question that started it, so each turn opens with an empty
    user message, which the chat shows as "question not returned".
    """
    responses, truncated = await _list_all(token, f"/{conversation_id}/responses")
    limit = asyncio.Semaphore(RESPONSE_FETCHES)

    async def turn(response: dict) -> list[dict]:
        async with limit:
            detail = await _history(token, f"/{conversation_id}/responses/{response.get('response_id')}")
        items: list[dict] = []
        for raw in detail.get("items_json") or []:
            try:
                item = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                continue
            if isinstance(item, dict):
                items.append(item)
        asked = any(i.get("type") == "message" and i.get("role") == "user" for i in items)
        return items if asked else [{"type": "message", "role": "user", "content": []}, *items]

    turns = await asyncio.gather(*(turn(r) for r in responses if r.get("response_id")))
    return [item for items in turns for item in items], truncated


@router.get("/conversations/{conversation_id}")
async def get_conversation(request: Request, response: Response,
                           conversation_id: str = Path(pattern=CONVERSATION_ID)):
    """One conversation as chat messages, oldest first, read from Genie One with the caller's token."""
    response.headers["Cache-Control"] = "no-store"  # answers stay out of the browser's disk cache
    token = await _configured_token(request)
    try:
        items, truncated = await _list_all(token, f"/{conversation_id}/items")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        # Until the Genie One API is switched on for the workspace, the route that serves conversation
        # items wants a wider scope than an app's user token carries. The responses are readable.
        logger.info("Genie One conversation items are not readable with this token; using its responses")
        items, truncated = await _items_from_responses(token, conversation_id)
    messages = _messages(items, conversation_id)
    if truncated:
        messages.append({"role": "assistant", "content": MSG_TRUNCATED})
    return {"conversation_id": conversation_id, "messages": messages}


def _response_items(payload: dict) -> list[dict]:
    """Output items of a stored response: `output` (public API) or `items_json` (workspace route)."""
    items = payload.get("output")
    if isinstance(items, list):
        return [i for i in items if isinstance(i, dict)]
    parsed: list[dict] = []
    for raw in payload.get("items_json") or []:
        try:
            item = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            continue
        if isinstance(item, dict):
            parsed.append(item)
    return parsed


@router.get("/conversations/{conversation_id}/responses/{response_id}")
async def get_response(request: Request, response: Response,
                       conversation_id: str = Path(pattern=CONVERSATION_ID),
                       response_id: str = Path(pattern=CONVERSATION_ID)):
    """State of one answer, for a chat whose stream was cut (reload, dropped connection).

    Disconnecting does not cancel a Genie One response, so the chat reads it here instead of asking again.
    """
    response.headers["Cache-Control"] = "no-store"
    token = await _configured_token(request)
    payload = await _history(token, f"/{conversation_id}/responses/{response_id}")
    items = _response_items(payload)
    messages = [i for i in items if i.get("type") == "message" and i.get("role") == "assistant"]
    final = [m for m in messages if _is_final(m)]
    status = str(payload.get("status") or ("completed" if final else "in_progress")).lower()
    if status == "in_progress":
        return {"status": "in_progress"}
    if status == "completed":
        chosen = final[-1] if final else (messages[-1] if messages else None)
        answer = _text(chosen, conversation_id) if chosen else ""
        return {"status": "completed", **({"answer": answer} if answer else {"message": MSG_UNFINISHED})}
    logger.warning("Genie One response %s ended %s: %s", response_id, status, str(payload.get("error"))[:500])
    return {"status": status, "message": MSG_INCOMPLETE}


@router.post("/chat")
async def chat(req: ChatRequest, request: Request):
    if not req.question.strip():
        raise HTTPException(422, "Include a non-empty question.")
    token = await _configured_token(request)
    return StreamingResponse(_with_heartbeat(_stream(req, token)), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
