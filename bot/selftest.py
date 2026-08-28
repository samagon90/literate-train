# -*- coding: utf-8 -*-
"""
Самопроверка без сети: парсинг initialData, оценка цен, состояние.
Запуск: python3 bot/selftest.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import avito  # noqa: E402
import market  # noqa: E402
import state  # noqa: E402

HTML = """<html><head><script>window.__initialData__ = %s;</script></head><body></body></html>"""

ITEM = {
    "id": 123456789,
    "title": "iPhone 13 128GB",
    "priceDetailed": {"value": 32000},
    "urlPath": "/simferopol/telefony/iphone_13_128gb_123456789",
    "location": {"name": "Симферополь"},
    "sortTimeStamp": 1700000000000,
    "images": [{"url": "//10.img.avito.st/image/1/1.abc"}],
}

DATA = {
    "location": {"name": "Республика Крым", "ddsId": 641560},
    "catalog": {"items": [ITEM, dict(ITEM, id=2, title="Чехол для iPhone 13", priceDetailed={"value": 500})]},
}


def check(name, cond):
    print(("PASS" if cond else "FAIL") + "  " + name)
    if not cond:
        sys.exit(1)


# --- парсинг HTML ---
data = avito.extract_initial_data(HTML % json.dumps(DATA))
check("extract_initial_data: объект найден", isinstance(data, dict) and "catalog" in data)

data_str = avito.extract_initial_data(HTML % json.dumps(json.dumps(DATA)))
check("extract_initial_data: строка с JSON найдена", isinstance(data_str, dict) and "catalog" in data_str)

items = avito.find_items_list(data)
norm = [avito.normalize_item(r) for r in items]
check("find_items_list + normalize", len(norm) == 2 and norm[0]["price"] == 32000 and norm[0]["id"] == 123456789)
check("normalize: изображение с префиксом https", norm[0]["images"][0].startswith("https://10.img.avito.st"))

# --- id региона/категории из страницы ---
ids = avito._extract_api_ids(data)
check("location_id извлечён", ids["location_id"] == 641560)

ITEM_CAT = dict(ITEM, category={"id": 84, "slug": "telefony"}, images=[{"140x105": "//11.img.avito.st/image/1/1.def"}])
ids2 = avito._extract_api_ids({"location": {"id": 641560}, "catalog": {"items": [ITEM_CAT]}})
check("category_id извлечён", ids2["category_id"] == 84)
it_img = avito.normalize_item(ITEM_CAT)
check("изображение из словаря размеров", it_img["images"] == ["https://11.img.avito.st/image/1/1.def"])

# --- блокировка ---
check("is_blocked: капча", avito.is_blocked(200, "Доступ ограничен: проблема с IP".encode()))
check("is_blocked: 403", avito.is_blocked(403, b""))
check("is_blocked: 439", avito.is_blocked(439, b""))
check("is_blocked: обычная страница", not avito.is_blocked(200, (HTML % "{}").encode()))

# --- оценка рынка ---
models_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reference_prices.json")
models = market.load_models(models_path)
check("загружена таблица моделей", len(models) > 20)

it = avito.normalize_item(ITEM)
m = market.match_model(models, it["title"])
check("модель iPhone 13 определена", m is not None and m["name"] == "iPhone 13")

search = {"min_price": 1000, "discount_pct": 15, "use_median": False, "exclude_words": ["чехол", "запчасти"]}
stats = {}
ev = market.evaluate(it, models, stats, search, 0)
check("iPhone 13 за 32к — не ниже порога 15% от 36к", not ev["bargain"] and ev["market"] == 36000 and 8 <= ev["pct"] <= 14)

it_bargain = dict(it, price=28000)
ev_b = market.evaluate(it_bargain, models, stats, search, 0)
check("iPhone 13 за 28к — выгодно (−22% от 36к)", ev_b["bargain"] and ev_b["market"] == 36000 and ev_b["pct"] >= 15)

it2 = dict(it, price=44000)
ev2 = market.evaluate(it2, models, stats, search, 0)
check("iPhone 13 за 44к — не выгодно", not ev2["bargain"])

it3 = dict(it, title="Чехол для iPhone 13", price=200)
ev3 = market.evaluate(it3, models, stats, search, 0)
check("чехол отсеян стоп-словами", not ev3["bargain"])

# --- медианы ---
market.update_median_stats(stats, [10000, 12000, 14000])
check("медиана 12000", stats["median"] == 12000)

# --- состояние ---
st = state.load(None)
state.save("/tmp/selftest_state.json", st)
st2 = state.load("/tmp/selftest_state.json")
check("сохранение/загрузка состояния", st2["meta"]["runs"] == 0)
os.remove("/tmp/selftest_state.json")

print("\nВсе проверки пройдены.")
