# -*- coding: utf-8 -*-
"""
Интерактивный Telegram-бот (опционально, не нужен для мониторинга).

Позволяет через Telegram: /start /help /status /ping
Работает на том же токене, что и монитор (долгий опрос getUpdates).

Запуск: BOT_TOKEN=... CHAT_ID=... python3 bot/bot.py
Можно запустить где угодно: локально, на Render/Koyeb (free tier) и т.п.
STATE_URL (необязательно) — публичная ссылка на state.json:
  https://raw.githubusercontent.com/ВАШ_РЕПО/state/state.json
"""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import util  # noqa: E402

API = "https://api.telegram.org/bot{token}/{method}"

HELP_TEXT = (
    "\U0001F916 <b>Авито-монитор</b>\n\n"
    "Команды:\n"
    "/status — состояние мониторинга и медианы цен\n"
    "/ping — проверка связи\n"
    "/help — эта справка\n\n"
    "Уведомления о выгодных ценах приходят автоматически."
)


def call(token, method, params):
    url = API.format(token=token, method=method)
    return util.post_form(url, params, timeout=40)


def load_state(url=None):
    path = os.path.join(os.getcwd(), "state.json")
    if url:
        try:
            status, body, _ = util.http_get(url, timeout=25)
            if status == 200:
                return json.loads(body.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            pass
    return None


def status_lines(state):
    if not state:
        return "\U0001F4AD Данных пока нет — монитор ещё не запускался."
    m = state.get("meta", {})
    runs = m.get("runs", 0)
    last = m.get("last_run_ts") or 0
    last_txt = time.strftime("%d.%m %H:%M UTC", time.gmtime(last)) if last else "—"
    out = ["\U0001F916 <b>Состояние мониторинга</b>", ""]
    out.append("Запусков: <b>%d</b> · последний: %s" % (runs, last_txt))
    if m.get("paused"):
        out.append("\u23F8 <b>На паузе</b>")
    out.append("")
    stats = state.get("stats", {})
    if stats:
        out.append("<b>Медианы цен:</b>")
        for sid, st in sorted(stats.items()):
            if st.get("median"):
                out.append("· %s: %s \u20bd (n=%d)" % (
                    sid, "{:,}".format(st["median"]).replace(",", "\u2009"), st.get("n", 0)))
    else:
        out.append("Медианы ещё копятся…")
    d = m.get("digest", {})
    if d.get("new") is not None:
        out.append("")
        out.append("С последнего дайджеста: новых %d, выгодных %d" % (d.get("new", 0), d.get("notified", 0)))
    return "\n".join(out)


def main():
    token = os.environ.get("BOT_TOKEN", "")
    chat_id = os.environ.get("CHAT_ID", "")
    state_url = os.environ.get("STATE_URL", "")
    if not token:
        print("Задайте BOT_TOKEN")
        sys.exit(1)
    offset = 0
    print("бот запущен (Ctrl+C — остановить)", flush=True)
    while True:
        try:
            resp = call(token, "getUpdates", {
                "timeout": 25, "offset": offset, "allowed_updates": json.dumps(["message"]),
            })
            for upd in resp.get("result", []):
                offset = max(offset, upd.get("update_id", 0) + 1)
                msg = upd.get("message") or {}
                text = (msg.get("text") or "").strip()
                from_id = msg.get("chat", {}).get("id")
                if not text or not from_id:
                    continue
                if chat_id and str(from_id) != str(chat_id):
                    continue  # отвечаем только владельцу
                cmd = text.split()[0].lower().split("@")[0]
                if cmd in ("/start", "/help"):
                    reply = HELP_TEXT
                elif cmd == "/ping":
                    reply = "\U0001F3D3 pong"
                elif cmd == "/status":
                    reply = status_lines(load_state(state_url))
                else:
                    reply = "Неизвестная команда. /help — список команд."
                try:
                    call(token, "sendMessage", {
                        "chat_id": from_id, "text": reply, "parse_mode": "HTML",
                        "disable_web_page_preview": "true",
                    })
                except Exception as e:  # noqa: BLE001
                    print("ошибка ответа: %r" % e)
        except Exception as e:  # noqa: BLE001
            print("ошибка поллинга: %r" % e)
            time.sleep(5)


if __name__ == "__main__":
    main()
