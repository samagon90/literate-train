# -*- coding: utf-8 -*-
"""
Состояние бота (state.json): какие объявления уже видели, статистика цен,
служебные метки. Файл хранится на отдельной git-ветке `state` репозитория
(в CI) или локально рядом со скриптом.
"""
import json
import os
import time

DEFAULTS = {
    "seen": {},   # search_id -> {item_id: {"price": int, "ts": ms, "notified": bool}}
    "stats": {},  # search_id -> {"prices": [...], "median": int, "n": int}
    "meta": {
        "baselined": {},      # search_id -> ts первого (тихого) скана
        "last_run_ts": 0,
        "runs": 0,
        "paused": False,
        "last_blocked_warn_ts": 0,
        "digest": {"since_ts": 0, "new": 0, "notified": 0, "last_sent_date": ""},
        "by_date": {},        # "YYYY-MM-DD" -> {"new": n, "notified": n}
    },
}


def load(path):
    state = json.loads(json.dumps(DEFAULTS))  # глубокая копия дефолтов
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            for key in DEFAULTS:
                if key in raw:
                    state[key] = raw[key]
            state.setdefault("meta", {})
            for k, v in DEFAULTS["meta"].items():
                state["meta"].setdefault(k, v)
        except Exception:  # noqa: BLE001
            pass
    return state


def save(path, state):
    if not path:
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def trim(state, retention_days=30, max_seen_per_search=4000):
    """Удаляет старые записи, чтобы state.json не разрастался."""
    now_ms = int(time.time() * 1000)
    cutoff = now_ms - retention_days * 24 * 3600 * 1000
    for sid in list(state["seen"].keys()):
        items = state["seen"][sid]
        kept = {k: v for k, v in items.items() if v.get("ts", 0) > cutoff}
        # при переполнении оставляем самые свежие
        if len(kept) > max_seen_per_search:
            kept = dict(sorted(kept.items(), key=lambda kv: kv[1].get("ts", 0))[-max_seen_per_search:])
        state["seen"][sid] = kept
    for date in list(state["meta"].get("by_date", {}).keys()):
        if date < time.strftime("%Y-%m-%d", time.gmtime(cutoff / 1000)):
            state["meta"]["by_date"].pop(date, None)
    return state
