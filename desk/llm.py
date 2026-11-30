"""The ONLY place in Desk that talks to a model provider (D-048).

ask_model(system, user) sends one request and returns the answer plus usage numbers.
Step 2: Groq only, one attempt. Retries come in step 3, logging in step 4.
"""
import os
import sys
import time
from urllib.parse import urlparse

import anthropic
import openai
from anthropic import AnthropicBedrock
from dotenv import load_dotenv
from openai import OpenAI

from desk import usage

load_dotenv()   # copies the values from .env into os.environ

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
MAX_ATTEMPTS = 3          # guide: max 3 attempts
BASE_DELAY_S = 1          # waits: 1 s, then 2 s (doubles each time = exponential backoff)


class FakeRateLimitError(Exception):
    """Raised on purpose when DESK_FAKE_429=1 or --fake-429 is used, to test retries (D-065)."""


class ModelCallFailed(Exception):
    """Raised when every attempt failed. Its message is meant for the user."""


# Errors worth retrying: they are usually temporary. Others (bad key, bad model name) are not.
RETRYABLE = (openai.RateLimitError,       # HTTP 429: too many requests
             openai.APITimeoutError,      # no answer within `timeout`
             openai.APIConnectionError,   # no network, DNS failure, ...
             anthropic.RateLimitError,    # the same three, from the anthropic SDK (Bedrock)
             anthropic.APITimeoutError,
             anthropic.APIConnectionError,
             FakeRateLimitError)


def _azure_base_url():
    """AZURE_OPENAI_ENDPOINT may be saved as https://x.services.ai.azure.com/ or .../openai/v1/responses.
    Keep only scheme + host, then add the v1 path (D-070)."""
    endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "")
    parts = urlparse(endpoint)
    if not parts.scheme or not parts.netloc:
        raise RuntimeError("AZURE_OPENAI_ENDPOINT is not set (or not a URL) in .env.")
    return f"{parts.scheme}://{parts.netloc}/openai/v1/"


# provider -> (env var with the key, function giving the base URL, env var with the model/deployment name)
PROVIDERS = {
    "groq": ("GROQ_API_KEY", lambda: GROQ_BASE_URL, "GROQ_MODEL"),
    "azure": ("AZURE_OPENAI_API_KEY", _azure_base_url, "AZURE_DEPLOYMENT"),
}


def _client_and_model(provider, model=None):
    if provider not in PROVIDERS:
        raise RuntimeError(f"Unknown provider '{provider}'. Use groq, azure or bedrock.")
    key_var, base_url, model_var = PROVIDERS[provider]
    key = os.environ.get(key_var)
    if not key:
        raise RuntimeError(f"{key_var} is not found in .env.")
    model = model or os.environ.get(model_var)
    if not model:
        raise RuntimeError(f"{model_var} is not set in .env.")
    # max_retries=0: the SDK would otherwise retry silently. Same OpenAI client for both providers.
    return OpenAI(api_key=key, base_url=base_url(), max_retries=0, timeout=30), model


def ask_model(system, user, model=None, temperature=None, fake_429=False, provider=None):
    """Send one system prompt + one user message, retrying temporary errors.
    provider: groq | azure | bedrock; None = LLM_PROVIDER from .env (D-072).
    Returns a dict with the answer and usage. Raises ModelCallFailed after MAX_ATTEMPTS."""
    provider = provider or os.environ.get("LLM_PROVIDER", "groq")
    fake_429 = fake_429 or os.environ.get("DESK_FAKE_429") == "1"
    spent, cap = usage.total_spend(), usage.max_spend()
    if cap and spent >= cap:                                       # THE spend-cap check
        raise ModelCallFailed(f"Spend cap reached: estimated ${spent:.4f} of MAX_SPEND_USD ${cap:.2f}. "
                              "Raise MAX_SPEND_USD in .env or switch LLM_PROVIDER to groq.")
    start = time.perf_counter()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            if fake_429:
                raise FakeRateLimitError("simulated 429 Too Many Requests")
            result = _call_once(provider, system, user, model, temperature)
            result["latency_ms"] = round((time.perf_counter() - start) * 1000)   # includes any retry waits
            result["attempts"] = attempt
            usage.log_call(result)                                 # one row in logs/usage.csv
            return result
        except RETRYABLE as err:
            if attempt == MAX_ATTEMPTS:
                raise ModelCallFailed(
                    f"Model call failed after {MAX_ATTEMPTS} attempts. "
                    f"Last error: {type(err).__name__}: {err}") from err
            wait = BASE_DELAY_S * 2 ** (attempt - 1)          # THE backoff line: 1, 2, 4, ...
            print(f"[attempt {attempt}/{MAX_ATTEMPTS}] {type(err).__name__}; retrying in {wait}s ...",
                  file=sys.stderr)
            time.sleep(wait)


def _call_once(provider, system, user, model=None, temperature=None):
    """One attempt, no retries."""
    if provider == "bedrock":
        return _call_bedrock(system, user, model, temperature)
    client, model = _client_and_model(provider, model)

    request = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},   # standing instructions: who Desk is
            {"role": "user", "content": user},       # the question
        ],
    }
    if temperature is not None:
        request["temperature"] = temperature

    response = client.chat.completions.create(**request)   # THE model call (same for groq and azure)

    return {
        "text": response.choices[0].message.content,
        "provider": provider,
        "model": model,
        "input_tokens": response.usage.prompt_tokens,
        "output_tokens": response.usage.completion_tokens,
        "est_cost": usage.est_cost(provider, response.usage.prompt_tokens, response.usage.completion_tokens),
    }


def _call_bedrock(system, user, model=None, temperature=None):
    """One attempt on Claude via AWS Bedrock. Different SDK and request shape from groq/azure."""
    if temperature is not None:
        raise RuntimeError("Claude Sonnet 5.5 does not accept a temperature setting. Leave out --temperature.")
    if not os.environ.get("AWS_ACCESS_KEY_ID") or not os.environ.get("AWS_SECRET_ACCESS_KEY"):
        raise RuntimeError("AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY are not set in .env.")
    model = model or os.environ.get("BEDROCK_MODEL_ID")
    if not model:
        raise RuntimeError("BEDROCK_MODEL_ID is not set in .env.")

    # Reads the AWS keys from the environment (loaded from .env). max_retries=0: our own retries.
    client = AnthropicBedrock(aws_region=os.environ.get("AWS_REGION", "us-east-1"), max_retries=0, timeout=60)
    response = client.messages.create(
        model=model,
        max_tokens=16000,
        system=system,                                   # Claude: system prompt is its own field
        messages=[{"role": "user", "content": user}],
    )
    if response.stop_reason == "refusal":                # Claude declined; not worth retrying
        raise RuntimeError("Claude declined to answer this request (stop_reason=refusal).")

    return {
        # content is a list of blocks (text, thinking, ...); keep only the text
        "text": "".join(block.text for block in response.content if block.type == "text"),
        "provider": "bedrock",
        "model": model,
        "input_tokens": response.usage.input_tokens,     # Claude names them input/output_tokens
        "output_tokens": response.usage.output_tokens,
        "est_cost": usage.est_cost("bedrock", response.usage.input_tokens, response.usage.output_tokens),
    }
