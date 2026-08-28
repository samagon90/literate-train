# -*- coding: utf-8 -*-
"""
Определение «выгодности» цены.

Два источника оценки рынка:
  1. Таблица моделей (reference_prices.json): точные цены по конкретным моделям
     (iPhone 13, PS5, MacBook Air M1 ...) — сопоставление по ключевым словам.
  2. Самообучающаяся медиана цен по каждой группе поиска (накапливается в
     state.json и уточняется с каждым запуском) — используется как запасной
     ориентир для товаров, которых нет в таблице моделей.

Объявление считается выгодным, если цена ниже рыночной на
`discount_pct` и выше `min_price` (отсев мусора вроде чехлов).
"""
import json
import os
import statistics


def normalize_title(s):
    s = (s or "").lower().replace("ё", "е")
    return " ".join(s.split())


def load_models(path):
    """Загружает таблицу моделей. Возвращает список dict."""
    if not path or not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get("models") or []
    out = []
    for m in data:
        if not isinstance(m, dict) or not m.get("market"):
            continue
        out.append(
            {
                "name": m.get("name") or m.get("id") or "",
                "keywords": [normalize_title(k) for k in m.get("keywords") or []],
                "market": int(m["market"]),
            }
        )
    # длинные ключевые слова важнее (iPhone 13 Pro ≠ iPhone 13)
    out.sort(key=lambda m: -max((len(k) for k in m["keywords"]), default=0))
    return out


def match_model(models, title):
    """
    Возвращает модель из таблицы по самому длинному ключевому слову,
    совпавшему с заголовком (чтобы «iPhone 13 Pro» не спутать с «iPhone 13»,
    а «PS5 Slim» — с «PS5»).
    """
    t = normalize_title(title)
    best = None  # (длина ключа, модель)
    for m in models:
        for kw in m["keywords"]:
            if kw and kw in t:
                if best is None or len(kw) > best[0]:
                    best = (len(kw), m)
                break
    return best[1] if best else None


def update_median_stats(stats, prices, keep=400):
    """
    Обновляет накопленную статистику цен группы поиска.
    stats: {"prices": [...], "median": x, "n": total}
    """
    stats.setdefault("prices", [])
    stats.setdefault("n", 0)
    for p in prices:
        if p and p > 0:
            stats["prices"].append(p)
            stats["n"] += 1
    if len(stats["prices"]) > keep:
        stats["prices"] = stats["prices"][-keep:]
    if len(stats["prices"]) >= 3:
        stats["median"] = int(round(statistics.median(stats["prices"])))
    return stats


def is_junk(title, exclude_words):
    t = normalize_title(title)
    return any(normalize_title(w) in t for w in exclude_words)


def market_price_for(item, models, stats, search):
    """
    Оценка рыночной цены объявления.
    Возвращает (market, source): market=None если оценить нельзя.
    source: "model" | "median" | None
    """
    m = match_model(models, item["title"])
    if m and item["price"]:
        return m["market"], "model", m["name"]
    if search.get("use_median") and stats.get("median") and stats.get("n", 0) >= search.get("min_samples", 25):
        return stats["median"], "median", None
    return None, None, None


def evaluate(item, models, stats, search, now_ms):
    """
    Полная оценка объявления. Возвращает dict:
      bargain: bool, market: int|None, pct: int, reason: str
    """
    price = item["price"]
    if not price or price < search.get("min_price", 0):
        return {"bargain": False, "market": None, "pct": 0, "reason": "цена ниже min_price или не распознана"}
    if is_junk(item["title"], search.get("exclude_words", [])):
        return {"bargain": False, "market": None, "pct": 0, "reason": "мусор/запчасти (стоп-слова)"}
    market, source, model_name = market_price_for(item, models, stats, search)
    if not market:
        return {"bargain": False, "market": None, "pct": 0, "reason": "нет оценки рынка (мало данных)"}
    if price >= market:
        return {"bargain": False, "market": market, "pct": 0, "reason": "цена не ниже рынка"}
    pct = int(round((1 - price / float(market)) * 100))
    threshold = search.get("discount_pct", 20)
    if pct < threshold:
        return {"bargain": False, "market": market, "pct": pct, "reason": "скидка %d%% < порога %d%%" % (pct, threshold)}
    return {
        "bargain": True,
        "market": market,
        "pct": pct,
        "source": source,
        "model": model_name,
        "reason": "ok",
    }
