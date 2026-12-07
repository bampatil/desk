"""Model access. The rest of Desk calls only ask_model() (D-048).

Sections: test-only fault injection · providers · ask_model (spend cap, retries, streaming, logging).
"""
import json
import os
import sys
import time
from functools import lru_cache
from urllib.parse import urlparse

import anthropic
import openai
from dotenv import load_dotenv

from desk import usage

load_dotenv()

MAX_ATTEMPTS = 3      # guide: at most 3 attempts
BASE_DELAY_S = 1      # backoff waits 1 s, 2 s, ...


class ModelCallFailed(Exception):
    """The call cannot succeed. The message is written for the user."""


# --- TEST ONLY: fake failures to prove the retry path (D-065) --------------------------------------
class FakeRateLimitError(Exception):
    pass


def _fake_429_if_enabled(flag):
    if flag or os.environ.get("DESK_FAKE_429") == "1":
        raise FakeRateLimitError("simulated 429 Too Many Requests")


# --- Providers --------------------------------------------------------------------------------------
# Each call function takes the same arguments and returns (text, input_tokens, output_tokens).

def _openai_style(client, system, messages, model, temperature, on_token, json_schema, tools):
    """Groq and Azure: OpenAI chat-completions format, system prompt as the first message."""
    request = {"model": model, "messages": [{"role": "system", "content": system}, *messages]}
    if temperature is not None:
        request["temperature"] = temperature
    if json_schema:      # structured-output mode: the provider forces the reply to match this schema (Ch 3)
        request["response_format"] = {"type": "json_schema",
                                      "json_schema": {"name": "reply", "strict": True, "schema": json_schema}}
    if tools:            # tool calling (Ch 6): the model may answer with tool_calls instead of text
        request["tools"] = tools
    if not on_token:
        r = client.chat.completions.create(**request)
        msg = r.choices[0].message
        calls = [{"id": c.id, "name": c.function.name, "arguments": c.function.arguments}
                 for c in (msg.tool_calls or [])]
        details = getattr(r.usage, "prompt_tokens_details", None)          # automatic prefix caching (D-133)
        cache = {"cached": getattr(details, "cached_tokens", 0) or 0, "cache_write": 0}
        return msg.content or "", r.usage.prompt_tokens, r.usage.completion_tokens, calls, cache

    pieces, usage_info = [], None
    for chunk in client.chat.completions.create(**request, stream=True,
                                                stream_options={"include_usage": True}):
        if chunk.choices and chunk.choices[0].delta.content:
            pieces.append(chunk.choices[0].delta.content)
            on_token(pieces[-1])
        usage_info = chunk.usage or usage_info          # token counts arrive in the last chunk
    return "".join(pieces), usage_info.prompt_tokens, usage_info.completion_tokens, [], NO_CACHE  # no tools here


NO_CACHE = {"cached": 0, "cache_write": 0}


def _to_claude(messages, tools):
    """OpenAI-format history and tools (what the agent keeps) → Claude's format (D-134).
    assistant tool_calls → tool_use blocks; role "tool" → tool_result blocks inside a user turn.
    Consecutive turns of the same role are merged (Claude expects user/assistant to alternate)."""
    out = []
    for m in messages:
        if m["role"] == "tool":
            role, blocks = "user", [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}]
        elif m["role"] == "assistant":
            role = "assistant"
            blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            blocks += [{"type": "tool_use", "id": c["id"], "name": c["function"]["name"],
                        "input": json.loads(c["function"]["arguments"] or "{}")} for c in m.get("tool_calls", [])]
        else:
            role, blocks = "user", [{"type": "text", "text": m["content"]}]
        if out and out[-1]["role"] == role:
            out[-1]["content"] += blocks
        else:
            out.append({"role": role, "content": blocks})
    claude_tools = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                     "input_schema": t["function"]["parameters"]} for t in (tools or [])]
    if claude_tools:                     # cache breakpoint after the last tool: system + tools = stable prefix
        claude_tools[-1]["cache_control"] = {"type": "ephemeral"}
    return out, claude_tools


def _bedrock(client, system, messages, model, temperature, on_token, json_schema, tools):
    """Claude on Bedrock: system prompt is a separate field; reply is a list of content blocks."""
    if temperature is not None:
        raise ModelCallFailed("Claude Sonnet 5.5 does not accept a temperature setting.")
    claude_messages, claude_tools = _to_claude(messages, tools)
    request = {"model": model, "max_tokens": 16000, "messages": claude_messages,
               "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]}   # D-133
    if claude_tools:
        request["tools"] = claude_tools
    if json_schema:      # Claude's structured-output mode: first text block is JSON in this shape (Ch 3)
        request["output_config"] = {"format": {"type": "json_schema", "schema": json_schema}}
    if not on_token:
        r = client.messages.create(**request)
    else:
        with client.messages.stream(**request) as stream:
            for piece in stream.text_stream:
                on_token(piece)
            r = stream.get_final_message()
    if r.stop_reason == "refusal":
        raise ModelCallFailed("Claude declined to answer this request.")
    text = "".join(b.text for b in r.content if b.type == "text")   # skip thinking blocks
    calls = [{"id": b.id, "name": b.name, "arguments": json.dumps(b.input)} for b in r.content if b.type == "tool_use"]
    read = r.usage.cache_read_input_tokens or 0                       # Claude counts cached input separately:
    write = r.usage.cache_creation_input_tokens or 0                  # total input = new + read + written
    return text, r.usage.input_tokens + read + write, r.usage.output_tokens, calls, {"cached": read,
                                                                                       "cache_write": write}


def _azure_base_url():
    # Accepts https://x.services.ai.azure.com/ or .../openai/v1/responses; keeps the host (D-070).
    url = urlparse(os.environ.get("AZURE_OPENAI_ENDPOINT", ""))
    return f"{url.scheme}://{url.netloc}/openai/v1/"


PROVIDERS = {
    "groq":    {"call": _openai_style, "keys": ["GROQ_API_KEY"], "model_env": "GROQ_MODEL"},
    "azure":   {"call": _openai_style, "keys": ["AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT"],
                "model_env": "AZURE_DEPLOYMENT"},
    "bedrock": {"call": _bedrock, "keys": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
                "model_env": "BEDROCK_MODEL_ID"},
}

RETRYABLE = (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError,
             anthropic.RateLimitError, anthropic.APITimeoutError, anthropic.APIConnectionError,
             FakeRateLimitError)


@lru_cache(maxsize=None)
def _client(provider):
    """One SDK client per provider, created on first use and reused (chat makes many calls).
    max_retries=0: the SDKs retry silently by default; ask_model does the retries."""
    if provider == "groq":
        return openai.OpenAI(api_key=os.environ["GROQ_API_KEY"], base_url="https://api.groq.com/openai/v1",
                             max_retries=0, timeout=30)
    if provider == "azure":
        return openai.OpenAI(api_key=os.environ["AZURE_OPENAI_API_KEY"], base_url=_azure_base_url(),
                             max_retries=0, timeout=30)
    return anthropic.AnthropicBedrock(aws_region=os.environ.get("AWS_REGION", "us-east-1"),
                                      max_retries=0, timeout=60)


MAX_WAIT_S = 30


def _retry_after(err):
    """Seconds the provider asks us to wait (the 'retry-after' header on a 429), capped; 0 if none given."""
    try:
        return min(float(err.response.headers.get("retry-after", 0)), MAX_WAIT_S)
    except (AttributeError, TypeError, ValueError):     # no response (timeout, fake 429) or an odd header
        return 0


# --- ask_model ----------------------------------------------------------------------------------------
def ask_model(system, user, history=None, provider=None, model=None, temperature=None,
              on_token=None, fake_429=False, json_schema=None, tools=None):
    """Ch 15 failover (D-148): try the provider; if it fails after its retries, try each LLM_FALLBACK provider.
    A rejected request (400: our fault) or the spend cap is NOT failed over: another provider would not fix it."""
    provider = provider or os.environ.get("LLM_PROVIDER", "groq")
    chain = [provider] + [p for p in os.environ.get("LLM_FALLBACK", "").split(",") if p and p != provider]
    for i, name in enumerate(chain):
        try:
            return _ask_one(system, user, history, name, model if i == 0 else None,
                            None if name == "bedrock" else temperature,   # Claude Sonnet 5.5 refuses temperature
                            on_token, fake_429 and i == 0, json_schema, tools)
        except ModelCallFailed as err:
            if i == len(chain) - 1 or "rejected" in str(err) or "Spend cap" in str(err):
                raise
            print(f"[failover] {name} failed ({str(err)[:80]}); trying {chain[i + 1]}", file=sys.stderr)


def _ask_one(system, user, history=None, provider=None, model=None, temperature=None,
             on_token=None, fake_429=False, json_schema=None, tools=None):
    """Send the system prompt, earlier messages (history) and a new user message; return the answer.

    on_token: called with each piece of the answer as it arrives (streaming). None = no streaming.
    json_schema: a JSON Schema dict; the reply text is then JSON in that shape (Ch 3).
    tools: tool schemas (Ch 6); result["tool_calls"] lists the calls the model asks for.
    user=None: send only the history (used after tool results, which are already in it).
    """
    provider = provider or os.environ.get("LLM_PROVIDER", "groq")
    cfg = PROVIDERS.get(provider)
    if not cfg:
        raise ModelCallFailed(f"Unknown provider '{provider}'. Use one of: {', '.join(PROVIDERS)}.")
    missing = [k for k in cfg["keys"] if not os.environ.get(k)]
    model = model or os.environ.get(cfg["model_env"])
    if missing or not model:
        raise ModelCallFailed(f"Set {', '.join(missing or [cfg['model_env']])} in .env.")

    spent, cap = usage.total_spend(), usage.max_spend()
    if cap and spent >= cap:
        raise ModelCallFailed(f"Spend cap reached: ${spent:.4f} of MAX_SPEND_USD ${cap:.2f}.")

    messages = [*(history or []), *([{"role": "user", "content": user}] if user is not None else [])]

    shown = []                         # pieces already printed; after that a retry would print twice
    def show(piece):
        shown.append(piece)
        on_token(piece)

    fake_429 = fake_429 or os.environ.get("DESK_FAKE_DOWN") == provider     # Ch 15: simulate one provider's outage
    start = time.perf_counter()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            _fake_429_if_enabled(fake_429)
            text, tokens_in, tokens_out, tool_calls, cache = cfg["call"](_client(provider), system, messages,
                                                                         model, temperature,
                                                                         show if on_token else None, json_schema,
                                                                         tools)
            break
        except RETRYABLE as err:
            if shown or attempt == MAX_ATTEMPTS:
                reason = "connection lost mid-answer" if shown else f"failed after {MAX_ATTEMPTS} attempts"
                raise ModelCallFailed(f"Model call {reason}. Last error: {type(err).__name__}: {err}") from err
            wait = max(BASE_DELAY_S * 2 ** (attempt - 1), _retry_after(err))   # a TPM limit needs seconds (D-113)
            print(f"[attempt {attempt}/{MAX_ATTEMPTS}] {type(err).__name__}; retrying in {wait}s ...",
                  file=sys.stderr)
            time.sleep(wait)
        except (openai.APIError, anthropic.APIError) as err:   # 400, 401, ...: retrying won't help
            raise ModelCallFailed(f"Model call rejected: {type(err).__name__}: {err}") from err

    result = {"text": text, "tool_calls": tool_calls, "provider": provider, "model": model, "attempts": attempt,
              "input_tokens": tokens_in, "output_tokens": tokens_out, "cached_tokens": cache["cached"],
              "cache_write_tokens": cache["cache_write"],
              "latency_ms": round((time.perf_counter() - start) * 1000),
              "est_cost": usage.est_cost(provider, tokens_in, tokens_out, cache["cached"], cache["cache_write"])}
    usage.log_call(result)
    return result
