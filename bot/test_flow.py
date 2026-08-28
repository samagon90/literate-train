# -*- coding: utf-8 -*-
"""
Интеграционная проверка полного цикла мониторинга (без сети):
сканирование → оценка → уведомления → состояние, на подставных объявлениях.

Запуск: python3 bot/test_flow.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import avito  # noqa: E402
import market  # noqa: E402
import monitor  # noqa: E402
import notify  # noqa: E402
import state as state_mod  # noqa: E402

NBSP = "\u2009"

FAKE_ITEMS = [
    {"id": 1001, "title": "iPhone 13 128GB чёрный", "price": 26000,
     "url_path": "/simferopol/telefony/iphone_13_1001",
     "location": "Симферополь", "sort_time": int(time.time() * 1000) - 300000, "images": []},
    {"id": 1002, "title": "PS5 Slim дисковая", "price": 30000,
     "url_path": "/sevastopol/igry_pristavki_i_programmy/ps5_1002",
     "location": "Севастополь", "sort_time": int(time.time() * 1000) - 600000,
     "images": ["https://x.img.avito.st/pic.jpg"]},
    {"id": 1003, "title": "Чехол для iPhone", "price": 300,
     "url_path": "/simferopol/telefony/chehol_1003",
     "location": "Симферополь", "sort_time": int(time.time() * 1000), "images": []},
    {"id": 1004, "title": "iPhone 15 128GB", "price": 51000,
     "url_path": "/simferopol/telefony/iphone_15_1004",
     "location": "Ялта", "sort_time": int(time.time() * 1000) - 900000, "images": []},
]


def check(name, cond):
    print(("PASS" if cond else "FAIL") + "  " + name)
    if not cond:
        sys.exit(1)


def main():
    orig = avito.fetch_search
    avito.fetch_search = lambda region, search, strategies, timeout=25, api_ids=None: (
        [dict(i) for i in FAKE_ITEMS if search["id"] != "macbook"],
        {"status": 200, "strategy": "html", "blocked": False, "size": 1, "url": "mock",
         "error": None, "api_ids": {"location_id": 641560, "category_id": 84}},
    )

    sent = []

    class FakeTG:
        enabled = True

        def send_text(self, text, disable_preview=True):
            sent.append(text)

        def send_photo_or_text(self, caption, photo_url):
            sent.append("[photo] " + caption)

    monitor.notify.Telegram = lambda t, c: FakeTG()

    cfg, _ = monitor.load_config()
    cfg["digest_hour_utc"] = -1
    cfg["jitter_seconds"] = [0, 0]  # в тесте паузы не нужны
    models = market.load_models(os.path.join(os.path.dirname(os.path.abspath(__file__)), cfg["models_file"]))
    state = state_mod.load(None)
    tg = FakeTG()

    # прогон 1 — тихий (baseline)
    s1 = monitor.scan_once(cfg, models, state, tg)
    print("run1:", s1, "| отправлено:", len(sent))
    check("первый прогон тихий", len(sent) == 0)
    check("api_ids сохранены", state["meta"]["api_ids"]["iphone"] == {"location_id": 641560, "category_id": 84})

    # прогон 2 — уведомления за выгодные цены
    s2 = monitor.scan_once(cfg, models, state, tg)
    print("run2:", s2, "| отправлено:", len(sent))
    for m in sent:
        print("   ->", m.replace("\n", " | ")[:170])
    check("iPhone 13 за 26к уведомлён", any("iPhone 13" in m and "26%s000" % NBSP in m for m in sent))
    check("PS5 Slim за 30к уведомлён", any("PS5 Slim" in m for m in sent))
    check("PS5 Slim определён по длинному ключу (рынок 43к)", any("43%s000" % NBSP in m for m in sent))
    check("чехол не уведомлён", not any("Чехол" in m for m in sent))
    check("iPhone 15 за 51к не уведомлён (скидка < 15%)", not any("iPhone 15" in m for m in sent))
    check("дедупликация между группами: ровно 2 уведомления", len(sent) == 2)
    check("notified отмечен глобально", state["seen"]["1001"]["notified"] and state["seen"]["1002"]["notified"])

    # прогон 3 — без повторов
    n_before = len(sent)
    s3 = monitor.scan_once(cfg, models, state, tg)
    print("run3:", s3, "| новых уведомлений:", len(sent) - n_before)
    check("повторных уведомлений нет", len(sent) == n_before)

    # прогон 4 — цена упала ещё на 10%+ → повторное уведомление
    FAKE_ITEMS[0]["price"] = 22000
    s4 = monitor.scan_once(cfg, models, state, tg)
    print("run4:", s4, "| отправлено всего:", len(sent))
    check("повторное уведомление при падении цены на 15%", len(sent) > n_before)
    check("текст о падении цены", any("скидка выросла" in m for m in sent[n_before:]))

    # состояние переживает сохранение/загрузку
    state_mod.save("state.test.json", state)
    state2 = state_mod.load("state.test.json")
    check("состояние переживает сохранение", state2["seen"]["1001"]["notified"] is True)
    check("медианы обучились", state2["stats"]["iphone"].get("median") == 28000)
    os.remove("state.test.json")

    # возраст и цены
    check("age_text", notify.age_text(int(time.time() * 1000) - 3600 * 1000, int(time.time() * 1000)) == "1 ч назад")
    check("price_text", notify.price_text(26000) == "26%s000" % NBSP)

    avito.fetch_search = orig
    print("\nИНТЕГРАЦИОННЫЙ ТЕСТ ПРОЙДЕН")


if __name__ == "__main__":
    main()
