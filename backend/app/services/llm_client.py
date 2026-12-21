"""Replaceable advisory LLM client with strict number grounding and PII stripping.

Supported providers via `.env` `LLM_PROVIDER`:
- `granite`: IBM Granite via watsonx.ai (default when configured)
- `anthropic`: Anthropic Claude Messages API
- `none`: deterministic template text only (default fallback)

Golden rules:
1. Never send customer personal data (names, phones, emails, addresses) to any LLM.
2. Validate every number in the LLM output against the computed facts JSON.
   If any number is not present in the facts JSON, reject and use `template_text`.
3. If the provider is `none`, misconfigured, unreachable, or times out, fall back
   silently to `template_text` and NEVER fail an agent run.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Keys stripped recursively before any JSON is sent to an LLM
_PII_KEYS = {
    "customer_name",
    "customer_phone",
    "customer_email",
    "customer_id",
    "cashier_name",
    "email",
    "phone",
    "address",
    "shipping_address",
    "full_name",
    "party_name",
    "notes",
    "user_id",
    "password",
    "token",
}

_NUMBER_RE = re.compile(r"(?<![A-Za-z_])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![A-Za-z_])")
_YEAR_LIKE_MIN = 1900
_YEAR_LIKE_MAX = 2100


def get_llm_status() -> dict[str, Any]:
    """Return safe, secret-free LLM configuration status for the Manager UI."""
    provider = (settings.LLM_PROVIDER or "none").strip().lower()
    if provider == "granite":
        configured = bool(settings.WATSONX_API_KEY and settings.WATSONX_PROJECT_ID)
        return {
            "provider": "granite",
            "configured": configured,
            "model": settings.WATSONX_MODEL_ID if configured else None,
            "label": (
                f"Connected: Granite ({settings.WATSONX_MODEL_ID})"
                if configured
                else "Not configured: using simple text"
            ),
        }
    if provider == "anthropic":
        configured = bool(settings.ANTHROPIC_API_KEY)
        return {
            "provider": "anthropic",
            "configured": configured,
            "model": settings.ANTHROPIC_MODEL if configured else None,
            "label": (
                f"Connected: Anthropic ({settings.ANTHROPIC_MODEL})"
                if configured
                else "Not configured: using simple text"
            ),
        }
    return {
        "provider": "none",
        "configured": False,
        "model": None,
        "label": "Not configured: using simple text",
    }


def sanitize_facts_for_llm(obj: Any) -> Any:
    """Recursively strip any customer or personal-data keys from facts JSON."""
    if isinstance(obj, dict):
        return {
            k: sanitize_facts_for_llm(v)
            for k, v in obj.items()
            if str(k).lower() not in _PII_KEYS
        }
    if isinstance(obj, list):
        return [sanitize_facts_for_llm(item) for item in obj]
    return obj


def _extract_allowed_numbers(obj: Any, out: set[float]) -> None:
    """Collect every numeric value appearing inside facts JSON (including numbers inside strings)."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        val = float(obj)
        out.add(round(abs(val), 4))
        out.add(round(abs(val), 2))
        out.add(round(abs(val), 1))
        out.add(float(round(abs(val))))
        return
    if isinstance(obj, str):
        for match in _NUMBER_RE.findall(obj):
            try:
                num = float(match.replace(",", ""))
                out.add(round(num, 4))
                out.add(round(num, 2))
                out.add(round(num, 1))
                out.add(float(round(num)))
            except ValueError:
                continue
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _extract_allowed_numbers(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _extract_allowed_numbers(item, out)


def validate_numbers_against_facts(text: str, facts: dict[str, Any]) -> tuple[bool, list[str]]:
    """Return (True, []) iff every number in `text` exists in `facts` JSON.

    Small structural numbers are never whitelisted blindly; only numbers actually
    present in the serialized facts (including dates/years contained in period
    strings or numeric fields) are allowed.
    """
    allowed: set[float] = set()
    _extract_allowed_numbers(facts, allowed)

    bad: list[str] = []
    for raw in _NUMBER_RE.findall(text or ""):
        cleaned = raw.replace(",", "")
        try:
            val = float(cleaned)
        except ValueError:
            continue
        # Check exact match up to rounding tolerance
        matched = any(abs(val - a) <= 0.011 for a in allowed)
        if not matched:
            bad.append(raw)
    return (len(bad) == 0, bad)


def _call_watsonx_granite(prompt: str, system_prompt: str) -> str:
    """Invoke IBM watsonx.ai IAM token exchange + Granite text generation API."""
    timeout = float(settings.LLM_TIMEOUT_SECONDS or 12.0)
    with httpx.Client(timeout=timeout) as client:
        tok_resp = client.post(
            "https://iam.cloud.ibm.com/identity/token",
            data={
                "grant_type": "urn:ibm:params:oauth:grant-type:apikey",
                "apikey": settings.WATSONX_API_KEY,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        tok_resp.raise_for_status()
        access_token = tok_resp.json()["access_token"]

        base_url = settings.WATSONX_URL.rstrip("/")
        gen_resp = client.post(
            f"{base_url}/ml/v1/text/generation?version=2024-05-31",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={
                "model_id": settings.WATSONX_MODEL_ID,
                "project_id": settings.WATSONX_PROJECT_ID,
                "input": f"{system_prompt}\n\n{prompt}",
                "parameters": {
                    "decoding_method": "greedy",
                    "max_new_tokens": 260,
                    "repetition_penalty": 1.05,
                },
            },
        )
        gen_resp.raise_for_status()
        data = gen_resp.json()
        results = data.get("results") or []
        return str(results[0].get("generated_text", "")).strip() if results else ""


def _call_anthropic(prompt: str, system_prompt: str) -> str:
    """Invoke Anthropic Messages API."""
    timeout = float(settings.LLM_TIMEOUT_SECONDS or 12.0)
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": settings.ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.ANTHROPIC_MODEL,
                "max_tokens": 300,
                "system": system_prompt,
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        content = data.get("content") or []
        parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        return "\n".join(parts).strip()


def generate_narrative(
    facts_json: dict[str, Any],
    template_text: str,
    *,
    system_prompt: str | None = None,
) -> tuple[str, str]:
    """Turn computed facts into plain-English narrative text.

    Returns `(narrative_text, provider_used)` where `provider_used` is one of:
    - `"granite"`
    - `"anthropic"`
    - `"template"` (used when LLM_PROVIDER=none, missing keys, error, timeout, or failed validation)
    """
    status = get_llm_status()
    if not status["configured"]:
        return template_text, "template"

    provider = status["provider"]
    safe_facts = sanitize_facts_for_llm(facts_json)
    sys_msg = system_prompt or (
        "You are a concise retail store analyst writing for a shop owner in India. "
        "Write 4 to 6 short, plain-English sentences using ONLY the numbers provided in the JSON. "
        "Do NOT invent, estimate, or round any new numbers. Do NOT mention customers."
    )
    user_prompt = (
        "Summarize these verified store facts in 4 to 6 short, clear sentences. "
        "Use ONLY numbers present in the JSON below:\n"
        f"{json.dumps(safe_facts, ensure_ascii=False, default=str)}"
    )

    try:
        if provider == "granite":
            text = _call_watsonx_granite(user_prompt, sys_msg)
        elif provider == "anthropic":
            text = _call_anthropic(user_prompt, sys_msg)
        else:
            return template_text, "template"

        if not text:
            return template_text, "template"

        ok, bad_nums = validate_numbers_against_facts(text, safe_facts)
        if not ok:
            logger.warning(
                "[llm_client] Rejected %s output due to ungrounded numbers: %s",
                provider,
                bad_nums,
            )
            return template_text, "template"

        return text, provider
    except Exception as exc:
        logger.warning("[llm_client] %s call failed, falling back to template: %s", provider, exc)
        return template_text, "template"
