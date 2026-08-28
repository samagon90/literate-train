# -*- coding: utf-8 -*-
"""
Отправка сообщений в Telegram (Bot API, только stdlib).
"""
import time

import util

API = "https://api.telegram.org/bot{token}/{method}"


class Telegram:
    def __init__(self, token, chat_id):
        self.token = token
        self.chat_id = str(chat_id)

    @property
    def enabled(self):
        return bool(self.token and self.chat_id)

    def _call(self, method, params):
        if not self.enabled:
            raise RuntimeError("токен/чат не заданы — работаю в режиме dry-run")
        url = API.format(token=self.token, method=method)
        data = dict(params)
        data["chat_id"] = self.chat_id
        return util.post_form(url, data, timeout=30)

    def send_text(self, text, disable_preview=True):
        if not self.enabled:
            return None
        return self._call("sendMessage", {
            "text": text,
            "disable_web_page_preview": "true" if disable_preview else "false",
        })

    def send_photo_or_text(self, caption, photo_url):
        """Фото объявления + подпись; при неудаче — просто текст."""
        if not self.enabled:
            return None
        try:
            return self._call("sendPhoto", {"photo": photo_url, "caption": caption})
        except Exception:  # noqa: BLE001
            try:
                return self._call("sendMessage", {
                    "text": caption,
                    "disable_web_page_preview": "false",
                })
            except Exception:  # noqa: BLE001
                return None


def age_text(ts_ms, now_ms):
    """«12 мин назад» / «3 ч назад» / «2 дн назад»."""
    if not ts_ms:
        return ""
    diff = max(0, (now_ms - ts_ms) / 1000.0)
    if diff < 60:
        return "только что"
    if diff < 3600:
        return "%d мин назад" % int(diff // 60)
    if diff < 86400:
        return "%d ч назад" % int(diff // 3600)
    return "%d дн назад" % int(diff // 86400)


def price_text(p):
    if p is None:
        return "—"
    return "{:,}".format(p).replace(",", "\u2009")


def bargain_message(item, market, pct, model_name, region_name, now_ms):
    """Текст уведомления о выгодном объявлении (или о дополнительном падении цены)."""
    lines = ["\U0001F4B8 Выгодная цена (\u2212%d%%)" % pct, ""]
    if model_name:
        lines[0] += " · %s" % model_name
    lines.append("<b>%s</b>" % item["title"].replace("<", "&lt;").replace(">", "&gt;"))
    if market:
        lines.append("Цена: <b>%s \u20bd</b> · Рынок: ~%s \u20bd" % (price_text(item["price"]), price_text(market)))
    else:
        lines.append("Цена: <b>%s \u20bd</b> · скидка выросла ещё на %d%%" % (price_text(item["price"]), pct))
    loc = item.get("location") or region_name
    age = age_text(item.get("sort_time"), now_ms)
    if age:
        loc += " · " + age
    lines.append("\U0001F4CD " + loc)
    url = "https://www.avito.ru" + item["url_path"]
    lines.append("\U0001F517 " + url)
    return "\n".join(lines)


def status_message(state, searches, region_name):
    """Сводка для /status или стартового сообщения."""
    m = state["meta"]
    lines = ["\U0001F916 <b>Авито-монитор · %s</b>" % region_name, ""]
    lines.append("Запусков: %d · последний %s" % (
        m.get("runs", 0),
        time.strftime("%d.%m %H:%M UTC", time.gmtime(m["last_run_ts"])) if m.get("last_run_ts") else "—",
    ))
    if m.get("paused"):
        lines.append("\u23F8 Мониторинг на паузе.")
    lines.append("")
    lines.append("<b>Статистика цен (медианы):</b>")
    any_stats = False
    for s in searches:
        st = state["stats"].get(s["id"]) or {}
        if st.get("median"):
            lines.append("· %s: %s \u20bd (n=%d)" % (
                s.get("label") or s["id"], price_text(st["median"]), st.get("n", 0)))
            any_stats = True
    if not any_stats:
        lines.append("· пока накапливается…")
    return "\n".join(lines)


def digest_message(state, since_ts, now_ts):
    """Дневной дайджест."""
    d = state["meta"].get("digest", {})
    hours = max(1, int((now_ts - since_ts) / 3600))
    lines = ["\U0001F4CA <b>Дайджест за %d ч</b>" % hours, ""]
    lines.append("· новых объявлений: <b>%d</b>" % d.get("new", 0))
    lines.append("· выгодных найдено: <b>%d</b>" % d.get("notified", 0))
    lines.append("· запусков сканера: %d" % d.get("runs", 0))
    return "\n".join(lines)


def blocked_message():
    return (
        "\u26A0\uFE0F <b>Авито заблокировал доступ</b> (капча/ограничение по IP).\n\n"
        "Так бывает с IP-адресами GitHub Actions. Бот продолжит попытки "
        "автоматически при следующих запусках.\n\n"
        "Если блокировки станут частыми — добавьте в секреты репозитория "
        "<code>AVITO_PROXY</code> (http://user:pass@host:port), и запросы "
        "пойдут через ваш прокси. Подробнее в README."
    )
