import json
import os
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

import psutil

from collector.transport import NoRedirect

MAX_RESPONSE = 16_384


def summarize(facts):
    provider = os.getenv("FAILURELENS_AI_PROVIDER", "").lower()
    origin = os.getenv("FAILURELENS_AI_URL", "").rstrip("/")
    model = os.getenv("FAILURELENS_AI_MODEL", "").strip()
    if provider not in {"ollama", "openai-compatible"} or not origin or not model:
        return "", "Deterministic summary"
    try:
        endpoint = urlsplit(origin)
        local = endpoint.hostname in {"127.0.0.1", "localhost", "::1"}
        if not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
            return "", "Provider address rejected"
        if endpoint.scheme != "https" and not (provider == "ollama" and local and endpoint.scheme == "http"):
            return "", "Provider address rejected"
        if provider == "ollama" and local:
            memory = psutil.virtual_memory()
            if memory.available < 768 * 1024 * 1024 or memory.percent >= 94:
                return "", "Deferred due to host memory pressure"
        prompt = (
            "Summarize the following measurement categories in at most 90 words. "
            "Express uncertainty. Do not invent evidence, name a process or recommend commands. "
            "Return plain text. Measurements: " + json.dumps(facts, ensure_ascii=True, allow_nan=False)
        )
        headers = {"Content-Type": "application/json"}
        if provider == "ollama":
            url = origin + "/api/generate"
            request = {"model": model, "prompt": prompt, "stream": False, "options": {"num_predict": 110}}
        else:
            key = os.getenv("FAILURELENS_AI_KEY", "")
            if not key:
                return "", "Provider credential unavailable"
            headers["Authorization"] = "Bearer " + key
            url = origin + "/chat/completions"
            request = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 140}
        outgoing = Request(url, data=json.dumps(request).encode(), headers=headers)
        with build_opener(NoRedirect()).open(outgoing, timeout=3) as response:
            payload = json.loads(response.read(MAX_RESPONSE))
        text = payload["response"] if provider == "ollama" else payload["choices"][0]["message"]["content"]
        return (text.strip()[:800], "Optional provider summary") if isinstance(text, str) and text.strip() else ("", "Provider returned no summary")
    except (URLError, ValueError, OSError, KeyError, IndexError, TypeError):
        return "", "Provider unavailable"
