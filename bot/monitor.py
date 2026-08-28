# -*- coding: utf-8 -*-
"""
Avito Monitor — главный модуль.

Сканирует объявления Авито по заданному региону и категориям, находит цены
ниже рыночных и шлёт уведомления в Telegram.

Запуск:  python3 bot/monitor.py   (конфиг: bot/config.json, состояние: state.json)

Переменные окружения:
  BOT_TOKEN   — токен Telegram-бота (иначе dry-run: только логи)
  CHAT_ID     — id чата для уведомлений
  AVITO_PROXY — необязательный http(s)-прокси для запросов к Авито
  DIAG=true   — режим диагностики: подробный дамп ответов Авито, без рассылки
  RESET_STATE=true — начать с чистого состояния
  PAUSED=true/false — поставить/снять паузу (через workflow_dispatch)
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import avito  # noqa: E402
import market  # noqa: E402
import notify  # noqa: E402
import state as state_mod  # noqa: E402
import util  # noqa: E402

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def load_config():
    path = os.environ.get("CONFIG_PATH") or os.path.join(SCRIPT_DIR, "config.json")
    with open(path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.setdefault("exclude_words", [])
    cfg.setdefault("max_notifications_per_run", 10)
    cfg.setdefault("jitter_seconds", [2, 7])
    cfg.setdefault("digest_hour_utc", 7)
    cfg.setdefault("blocked_warn_interval_h", 6)
    cfg.setdefault("retention_days", 30)
    cfg.setdefault("timeout", 25)
    cfg.setdefault("strategies", ["html", "api9"])
    cfg.setdefault("models_file", "reference_prices.json")
    for s in cfg["searches"]:
        s.setdefault("min_price", 500)
        s.setdefault("discount_pct", 20)
        s.setdefault("use_median", False)
        s.setdefault("min_samples", 25)
        s.setdefault("max_pages", 1)
    return cfg, path


def fmt_price(p):
    return notify.price_text(p)


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def run_diag(cfg, models_file):
    """Подробная диагностика ответов Авито — выводится в лог GitHub Actions."""
    log("=== ДИАГНОСТИКА АВИТО ===")
    region = cfg["region"]
    for search in cfg["searches"]:
        url = avito.build_search_url(region["slug"], search)
        log("--- search=%s url=%s" % (search["id"], url))
        try:
            status, body, _ = util.http_get(
                url, headers=util.DESKTOP_HEADERS, timeout=cfg["timeout"], with_proxy=True
            )
        except Exception as e:  # noqa: BLE001
            log("ОШИБКА СЕТИ: %r" % e)
            continue
        log("status=%s size=%d blocked=%s" % (status, len(body), avito.is_blocked(status, body)))
        text = body.decode("utf-8", "replace")
        data = avito.extract_initial_data(text)
        if data:
            log("initialData: найден, ключи верхнего уровня: %s" % ", ".join(list(data.keys())[:40]))
        else:
            log("initialData: НЕ НАЙДЕН. Начало страницы: %r" % text[:300])
            continue
        items_raw = avito.find_items_list(data)
        items = [avito.normalize_item(r) for r in items_raw]
        log("сырых объявлений: %d, нормализовано: %d" % (len(items_raw), len([i for i in items if i])))
        if items:
            log("пример объявления: %s" % json.dumps(items[0], ensure_ascii=False)[:600])
        ids = avito._extract_api_ids(data)
        log("числовые id из страницы: %s" % json.dumps(ids, ensure_ascii=False))
        if "location" in data and isinstance(data["location"], dict):
            log("location: %s" % json.dumps(data["location"], ensure_ascii=False)[:400])
        cats = avito.extract_category_links(text, region["slug"])
        if cats:
            log("категории региона: %s" % ", ".join(cats[:40]))
        # пробуем мобильное API
        for v in (9, 11):
            try:
                api_url = avito.build_api_url(
                    ids.get("location_id") or 0, ids.get("category_id") or 0, search, api_version=v
                )
                st2, body2, _ = util.http_get(
                    api_url, headers={"Accept": "application/json"}, timeout=cfg["timeout"], with_proxy=True
                )
                log("api%d: status=%s size=%d head=%r" % (v, st2, len(body2), body2[:150]))
            except Exception as e:  # noqa: BLE001
                log("api%d: ошибка — %r" % (v, e))
        util.jitter_sleep(*cfg["jitter_seconds"])
    log("=== КОНЕЦ ДИАГНОСТИКИ ===")


def scan_once(cfg, models, state, tg):
    """Один полный цикл сканирования. Возвращает сводку для лога."""
    region = cfg["region"]
    now_ms = int(time.time() * 1000)
    summary = {"new": 0, "notified": 0, "blocked": 0, "errors": 0, "searches": 0}
    sent_this_run = 0
    cap = cfg["max_notifications_per_run"]

    seen = state["seen"]  # глобальная дедупликация по id объявления
    sent_ids = set()      # уже отправлено в этом запуске (защита от дублей между группами)
    for search in cfg["searches"]:
        sid = search["id"]
        stats = state["stats"].setdefault(sid, {})
        baselined = state["meta"]["baselined"].get(sid)
        api_ids = state["meta"].setdefault("api_ids", {}).get(sid) or {}

        items, meta = avito.fetch_search(
            region, search, cfg["strategies"], timeout=cfg["timeout"], api_ids=api_ids
        )
        if meta.get("api_ids") and (meta["api_ids"].get("location_id") or meta["api_ids"].get("category_id")):
            state["meta"]["api_ids"][sid] = meta["api_ids"]
        summary["searches"] += 1
        if meta["blocked"]:
            summary["blocked"] += 1
        if meta["error"]:
            summary["errors"] += 1
            log("search %s: ошибка — %s" % (sid, meta["error"]))
        if not items:
            if not meta["blocked"] and not meta["error"]:
                log("search %s: объявлений нет (url=%s)" % (sid, meta["url"]))
            util.jitter_sleep(*cfg["jitter_seconds"])
            continue
        log("search %s: получено %d объявлений (%s, HTTP %s)" % (
            sid, len(items), meta["strategy"], meta["status"]))

        # 1) обучаем статистику медиан на всех валидных ценах
        prices = [it["price"] for it in items if it["price"]]
        market.update_median_stats(stats, prices)

        # 2) разбираем объявления
        candidates = []
        for it in items:
            if not it:
                continue
            key = str(it["id"])
            prev = seen.get(key)
            if prev is None:
                summary["new"] += 1
                prev = seen[key] = {"price": it["price"], "ts": now_ms, "notified": False, "sid": sid}
            else:
                old_price = prev.get("price")
                prev["price"] = it["price"]
                prev["ts"] = now_ms
                if (baselined and prev.get("notified") and it["price"] and old_price
                        and old_price - it["price"] >= old_price * 0.10):
                    # объявление уже отправляли — сообщим, что цена упала ещё на 10%+
                    candidates.append(({
                        "bargain": True, "market": None,
                        "pct": int(round((old_price - it["price"]) / float(old_price) * 100)),
                        "reason": "цена упала",
                    }, it))
            if not baselined:
                continue  # первый (тихий) прогон — только учимся
            if prev.get("notified"):
                continue  # уже отправляли (падение цены выше учтено отдельно)
            ev = market.evaluate(it, models, stats, search, now_ms)
            if ev["bargain"]:
                candidates.append((ev, it))

        # 3) отмечаем первый прогон
        if not baselined:
            state["meta"]["baselined"][sid] = now_ms
            log("search %s: первый прогон — уведомления пропущены (обучаюсь)" % sid)

        # 4) отправляем самые выгодные
        candidates.sort(key=lambda c: -c[0]["pct"])
        for ev, it in candidates:
            if sent_this_run >= cap:
                log("достигнут лимит %d уведомлений за запуск" % cap)
                break
            if str(it["id"]) in sent_ids:
                continue
            msg = notify.bargain_message(it, ev["market"], ev["pct"], ev.get("model"), region.get("name", ""), now_ms)
            try:
                if it["images"]:
                    tg.send_photo_or_text(msg, it["images"][0])
                else:
                    tg.send_text(msg)
                sent_this_run += 1
                summary["notified"] += 1
                sent_ids.add(str(it["id"]))
                seen[str(it["id"])]["notified"] = True
                log("уведомление: %s | %s ₽ (−%d%%)" % (it["title"][:50], fmt_price(it["price"]), ev["pct"]))
            except Exception as e:  # noqa: BLE001
                log("не удалось отправить в Telegram: %r" % e)
            time.sleep(1.1)  # щадим Telegram API

        util.jitter_sleep(*cfg["jitter_seconds"])
    return summary


def maybe_send_digest(cfg, state, tg):
    now = time.time()
    if cfg["digest_hour_utc"] is None or cfg["digest_hour_utc"] < 0:
        return
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    d = state["meta"].setdefault("digest", {"since_ts": now, "new": 0, "notified": 0, "runs": 0, "last_sent_date": ""})
    d.setdefault("since_ts", now)
    if (time.gmtime(now).tm_hour == cfg["digest_hour_utc"]
            and d.get("last_sent_date") != today
            and d.get("runs", 0) > 0):
        msg = notify.digest_message(state, d["since_ts"], now)
        try:
            tg.send_text(msg)
            log("отправлен дневной дайджест")
        except Exception as e:  # noqa: BLE001
            log("дайджест не отправлен: %r" % e)
        d.update({"since_ts": now, "new": 0, "notified": 0, "runs": 0, "last_sent_date": today})


def main():
    cfg, cfg_path = load_config()
    models_file = os.environ.get("MODELS_PATH") or os.path.join(SCRIPT_DIR, cfg["models_file"])
    models = market.load_models(models_file)
    region = cfg["region"]

    state_path = os.path.join(os.getcwd(), "state.json")
    if os.environ.get("RESET_STATE", "").lower() == "true":
        if os.path.exists(state_path):
            os.remove(state_path)
        log("состояние сброшено")
    state = state_mod.load(state_path)

    tg = notify.Telegram(os.environ.get("BOT_TOKEN", ""), os.environ.get("CHAT_ID", ""))
    if not tg.enabled:
        log("BOT_TOKEN/CHAT_ID не заданы — dry-run (уведомления только в лог)")

    # диагностика
    if os.environ.get("DIAG", "").lower() == "true":
        run_diag(cfg, models_file)
        return

    # управление паузой (workflow_dispatch)
    pause_req = os.environ.get("PAUSED", "")
    if pause_req.lower() in ("true", "false"):
        state["meta"]["paused"] = pause_req.lower() == "true"
        log("пауза: %s" % state["meta"]["paused"])

    if state["meta"].get("paused"):
        log("мониторинг на паузе — пропускаю сканирование")
        state_mod.save(state_path, state_mod.trim(state, cfg["retention_days"]))
        return

    state["meta"]["runs"] = state["meta"].get("runs", 0) + 1
    state["meta"]["last_run_ts"] = int(time.time())
    now_ms = int(time.time() * 1000)

    summary = scan_once(cfg, models, state, tg)

    # предупреждение о блокировке (не чаще раза в N часов)
    if summary["blocked"] >= summary["searches"] and summary["searches"] > 0:
        last_warn = state["meta"].get("last_blocked_warn_ts", 0)
        if now_ms - last_warn > cfg["blocked_warn_interval_h"] * 3600 * 1000:
            try:
                tg.send_text(notify.blocked_message())
                state["meta"]["last_blocked_warn_ts"] = now_ms
            except Exception as e:  # noqa: BLE001
                log("предупреждение о блокировке не отправлено: %r" % e)

    # счётчики дайджеста и по дням
    d = state["meta"].setdefault("digest", {"since_ts": now_ms / 1000.0, "new": 0, "notified": 0, "runs": 0, "last_sent_date": ""})
    d["new"] = d.get("new", 0) + summary["new"]
    d["notified"] = d.get("notified", 0) + summary["notified"]
    d["runs"] = d.get("runs", 0) + 1
    today = time.strftime("%Y-%m-%d", time.gmtime())
    by_date = state["meta"].setdefault("by_date", {}).setdefault(today, {"new": 0, "notified": 0})
    by_date["new"] += summary["new"]
    by_date["notified"] += summary["notified"]

    maybe_send_digest(cfg, state, tg)

    state_mod.save(state_path, state_mod.trim(state, cfg["retention_days"]))

    log("ИТОГ: новых=%d, уведомлений=%d, ошибок=%d, блокировок=%d, запуск #%d" % (
        summary["new"], summary["notified"], summary["errors"], summary["blocked"], state["meta"]["runs"]))
    log("медианы: %s" % ", ".join(
        "%s=%s₽" % (sid, fmt_price(st.get("median"))) for sid, st in state["stats"].items() if st.get("median")
    ) or "—")


if __name__ == "__main__":
    main()
