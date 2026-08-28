# -*- coding: utf-8 -*-
"""
Получение и разбор объявлений Авито (только stdlib).

Стратегии (по порядку, при сбое переходим к следующей):
  1. "html" — обычная страница поиска региона, JSON в window.__initialData__
     (это то, что рендерит сам сайт — самый надёжный источник данных).
  2. "api9" — мобильное API m.avito.ru/api/9/items (нужны числовые
     locationId/categoryId из конфига).
"""
import json
import re
import urllib.parse

import util

MOBILE_API_KEY = "af0deccbgcgidddjgnvljitntccdduijhdinfgjgfjir"
BLOCK_MARKERS = ("доступ ограничен", "hcaptcha", "captcha", "проблема с ip")


class FetchError(Exception):
    """Ошибка получения данных (сеть/блокировка/парсинг)."""


def build_search_url(region_slug, search, page=1):
    """URL поиска по региону: https://www.avito.ru/{region}/{category}?q=...&s=104"""
    url = "https://www.avito.ru/%s/%s" % (region_slug, search["path"])
    params = []
    q = (search.get("query") or "").strip()
    if q:
        params.append(("q", q))
    params.append(("s", "104"))  # сортировка: по дате (сначала новые)
    if page and page > 1:
        params.append(("p", str(page)))
    for k, v in (search.get("params") or {}).items():
        params.append((k, str(v)))
    if params:
        url += "?" + "&".join("%s=%s" % (k, urllib.parse.quote_plus(v)) for k, v in params)
    return url


def build_api_url(loc_id, cat_id, search, page=1, api_version=9):
    """URL мобильного API. Работает только если заданы числовые id."""
    if not loc_id or not cat_id:
        raise FetchError("для api9 нужны числовые location_id и category_id")
    params = {
        "key": MOBILE_API_KEY,
        "locationId": str(loc_id),
        "categoryId": str(cat_id),
        "sort": "date",
        "display": "list",
        "page": str(page),
        "limit": "30",
    }
    q = (search.get("query") or "").strip()
    if q:
        params["query"] = q
    qs = urllib.parse.urlencode(params)
    return "https://m.avito.ru/api/%d/items?%s" % (api_version, qs)


def _parse_json_value(text, offset):
    """Разбирает одно JSON-значение (объект или строку) начиная с offset."""
    decoder = json.JSONDecoder()
    for open_ch in ("{", '"'):
        start = text.find(open_ch, offset)
        if start == -1:
            continue
        try:
            value, _ = decoder.raw_decode(text[start:])
            if isinstance(value, str):  # двойная кодировка "…"
                value = json.loads(value)
            return value
        except ValueError:
            continue
    return None


def extract_initial_data(html_text):
    """
    Достаёт window.__initialData__ из HTML страницы поиска.
    Устойчиво к разным вариантам записи (объект, строка, script-тег).
    """
    marker = "__initialData__"
    idx = html_text.find(marker)
    if idx != -1:
        eq = html_text.find("=", idx)
        if eq != -1:
            data = _parse_json_value(html_text, eq + 1)
            if isinstance(data, dict):
                return data
    # запасной вариант: <script type="application/json">…</script>
    for m in re.finditer(r'<script[^>]+type="application/json"[^>]*>(.*?)</script>', html_text, re.S):
        try:
            data = json.loads(m.group(1))
            if isinstance(data, dict):
                return data
        except ValueError:
            continue
    return None


def find_items_list(data):
    """Рекурсивно ищет список объявлений (catalog.items) внутри initialData."""
    found = []

    def walk(node, depth=0):
        if depth > 10 or found:
            return
        if isinstance(node, dict):
            items = node.get("items")
            if isinstance(items, list) and items and isinstance(items[0], dict):
                first = items[0]
                if "id" in first and ("priceDetailed" in first or "price" in first):
                    found.append(items)
                    return
            for v in node.values():
                walk(v, depth + 1)
        elif isinstance(node, list):
            for v in node[:50]:
                walk(v, depth + 1)

    walk(data)
    return found[0] if found else []


def normalize_item(raw):
    """Приводит «сырое» объявление к единому виду. Возвращает dict или None."""
    try:
        pid = raw.get("id")
        if pid is None:
            pid = raw.get("itemId")
        if pid is None or isinstance(pid, dict):
            return None

        price = None
        pd = raw.get("priceDetailed")
        if isinstance(pd, dict):
            price = pd.get("value")
        if price is None:
            p2 = raw.get("price")
            price = p2.get("value") if isinstance(p2, dict) else p2
        if isinstance(price, str):
            digits = re.sub(r"[^\d.]", "", price.replace(",", "."))
            price = float(digits) if digits else None
        if isinstance(price, (int, float)):
            price = int(round(price))

        loc = None
        lc = raw.get("location")
        if isinstance(lc, dict):
            loc = lc.get("name")

        ts = raw.get("sortTimeStamp")
        if ts is None and raw.get("time") is not None:
            t = raw["time"]
            if isinstance(t, (int, float)):
                ts = int(t) * 1000 if t < 10 ** 11 else int(t)

        images = []
        imgs = raw.get("images")
        if isinstance(imgs, list):
            for im in imgs[:4]:
                u = None
                if isinstance(im, dict):
                    u = im.get("url") or im.get("imageUrl") or im.get("src")
                    if not u:  # словарь вида {"140x105": "https://..."}
                        for v in im.values():
                            if isinstance(v, str) and (v.startswith("http") or v.startswith("//")):
                                u = v
                                break
                elif isinstance(im, str):
                    u = im
                if u:
                    if u.startswith("//"):
                        u = "https:" + u
                    images.append(u)

        return {
            "id": int(pid),
            "title": str(raw.get("title") or "").strip(),
            "price": price,
            "url_path": str(raw.get("urlPath") or ""),
            "location": loc,
            "sort_time": ts,  # мс, epoch
            "images": images,
        }
    except Exception:  # noqa: BLE001
        return None


def is_blocked(status, body_bytes):
    """Похоже ли, что Авито показал капчу/блокировку."""
    if status in (403, 429, 439):
        return True
    head = body_bytes[:4000].decode("utf-8", "replace").lower()
    return any(m in head for m in BLOCK_MARKERS)


def _extract_api_ids(data):
    """
    Достаёт числовые id региона и категории из initialData страницы —
    они нужны для запасной стратегии мобильного API.
    """
    ids = {"location_id": None, "category_id": None}
    if not isinstance(data, dict):
        return ids
    loc = data.get("location")
    if isinstance(loc, dict):
        for key in ("id", "ddsId", "locationId"):
            if loc.get(key):
                try:
                    ids["location_id"] = int(loc[key])
                    break
                except (TypeError, ValueError):
                    continue
    for raw in find_items_list(data)[:10]:
        cat = raw.get("category")
        if isinstance(cat, dict) and cat.get("id"):
            try:
                ids["category_id"] = int(cat["id"])
                break
            except (TypeError, ValueError):
                pass
        if raw.get("categoryId"):
            try:
                ids["category_id"] = int(raw["categoryId"])
                break
            except (TypeError, ValueError):
                pass
    return ids


def fetch_search(region, search, strategies, timeout=25, api_ids=None):
    """
    Получает объявления по поисковому запросу.
    Возвращает (items, meta), где meta — {status, strategy, blocked, size, url, error, api_ids}.
    api_ids: ранее обнаруженные числовые id региона/категории (для мобильного API).
    """
    api_ids = api_ids or {}
    last_error = None
    for strategy in strategies:
        url = None
        body = b""
        status = None
        try:
            if strategy == "html":
                url = build_search_url(region["slug"], search)
                status, body, _ = util.http_get(
                    url, headers=util.DESKTOP_HEADERS, timeout=timeout, with_proxy=True
                )
                if is_blocked(status, body):
                    raise FetchError("блокировка/captcha (HTTP %s)" % status)
                data = extract_initial_data(body.decode("utf-8", "replace"))
                if not data:
                    raise FetchError("не найден __initialData__")
                raw_items = find_items_list(data)
                items = [it for it in (normalize_item(r) for r in raw_items) if it]
                if not items:
                    raise FetchError("initialData есть, но объявлений в нём нет")
                return items, {
                    "status": status,
                    "strategy": strategy,
                    "blocked": False,
                    "size": len(body),
                    "url": url,
                    "error": None,
                    "api_ids": _extract_api_ids(data),
                }
            elif strategy in ("api9", "api11"):
                loc_id = int(region.get("location_id") or api_ids.get("location_id") or 0)
                cat_id = int(search.get("category_id") or api_ids.get("category_id") or 0)
                url = build_api_url(loc_id, cat_id, search, api_version=int(strategy[-1]))
                status, body, _ = util.http_get(
                    url,
                    headers={"Accept": "application/json", "Referer": "https://m.avito.ru/"},
                    timeout=timeout,
                    with_proxy=True,
                )
                if is_blocked(status, body):
                    raise FetchError("блокировка/captcha (HTTP %s)" % status)
                data = json.loads(body.decode("utf-8", "replace"))
                # варианты расположения списка: result.catalog.items | catalog.items | result.items | items
                result = data.get("result") if isinstance(data.get("result"), dict) else {}
                raw_items = None
                for candidate in (result.get("catalog"), data.get("catalog"), result, data):
                    if isinstance(candidate, dict) and isinstance(candidate.get("items"), list):
                        raw_items = candidate["items"]
                        break
                raw_items = raw_items or []
                items = [it for it in (normalize_item(r) for r in raw_items) if it]
            else:
                raise FetchError("неизвестная стратегия: %s" % strategy)
            return items, {
                "status": status,
                "strategy": strategy,
                "blocked": False,
                "size": len(body),
                "url": url,
                "error": None,
                "api_ids": {},
            }
        except Exception as e:  # noqa: BLE001
            last_error = "%s: %s" % (type(e).__name__, str(e)[:200])
            continue
    # все стратегии не сработали
    return [], {
        "status": None,
        "strategy": None,
        "blocked": last_error is not None and "блокировка" in (last_error or "").lower(),
        "size": 0,
        "url": None,
        "error": last_error,
        "api_ids": {},
    }


def extract_category_links(html_text, region_slug):
    """Список категорий региона (для диагностики): /{region}/{category-slug}"""
    pat = re.compile(r'href="/(%s)/[a-z0-9_]+(?:/[^"?#]*)?' % re.escape(region_slug))
    seen = set()
    for m in pat.finditer(html_text):
        path = m.group(0)[6:]
        if "/" in path[len(region_slug) + 1:]:
            continue  # пропускаем ссылки на объявления, берём только категории
        seen.add(m.group(0)[6:])
    return sorted(seen)
