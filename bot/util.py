# -*- coding: utf-8 -*-
"""
Общие HTTP-хелперы (только стандартная библиотека Python, без зависимостей).

Важно: прокси применяется только к запросам к Авито (env AVITO_PROXY),
запросы к Telegram всегда идут напрямую.
"""
import gzip
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request

# Несколько реалистичных User-Agent — ротация снижает шанс блокировки.
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36 Edg/127.0.0.0",
]

DESKTOP_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Sec-Ch-Ua": '"Chromium";v="126", "Not/A)Brand";v="8"',
}


def _proxy_handler():
    """Прокси из env (только для Авито)."""
    p = os.environ.get("AVITO_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if not p:
        return None
    return urllib.request.ProxyHandler({"http": p, "https": p})


def _build_opener(with_proxy):
    handlers = [urllib.request.HTTPSHandler()]
    if with_proxy:
        ph = _proxy_handler()
        if ph:
            handlers.append(ph)
    return urllib.request.build_opener(*handlers)


def http_get(url, headers=None, timeout=25, retries=2, with_proxy=False, opener=None):
    """
    GET-запрос. Возвращает (status, bytes, headers_dict).
    При 4xx не повторяет; при 5xx/сетевых ошибках — до `retries` повторов.
    """
    hs = dict(headers or {})
    hs.setdefault("User-Agent", random.choice(USER_AGENTS))
    hs.setdefault("Accept-Encoding", "gzip, deflate")
    if opener is None:
        opener = _build_opener(with_proxy)
    last_err = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=hs)
        try:
            with opener.open(req, timeout=timeout) as resp:
                body = resp.read()
                if body[:2] == b"\x1f\x8b":  # gzip magic
                    body = gzip.decompress(body)
                return resp.status, body, dict(resp.headers)
        except urllib.error.HTTPError as e:
            last_err = e
            status = e.code
            body = b""
            try:
                body = e.read()
            except Exception:
                pass
            if 400 <= status < 500:  # клиентские ошибки не повторяем
                return status, body, {}
        except Exception as e:  # noqa: BLE001
            last_err = e
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    raise last_err if last_err else RuntimeError("http_get failed: %s" % url)


def post_form(url, data, timeout=25):
    """POST application/x-www-form-urlencoded, возвращает распарсенный JSON."""
    body = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": random.choice(USER_AGENTS),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        raw = b""
        try:
            raw = e.read()
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError("HTTP %s: %s" % (e.code, raw[:300].decode("utf-8", "replace")))
    return json.loads(raw.decode("utf-8", "replace"))


def jitter_sleep(lo=2.0, hi=7.0):
    """Случайная пауза между запросами — чтобы не выглядеть ботом."""
    if hi > lo and lo >= 0:
        time.sleep(random.uniform(lo, hi))
