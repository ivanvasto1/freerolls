"""Фрироллы Pokeroff: собирает фрироллы по нашим румам, постит в TG (ES/EN) и пишет freerolls.json для сайта.

Источники (по порядку):
  1. pokerpasswords.com — JSON-LD события, время в UTC (основной).
  2. freerollpass.com   — HTML-список, время в поясе, который сайт показывает на странице (запасной).
  3. manual_freerolls.json — фрироллы, которые команда вписывает руками (приватные от румов).

Если 3 дня подряд не находится ни одного актуального фрироллa, бот шлёт алерт в ALERT_CHAT_ID.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

BOT_TOKEN = os.environ.get("BOT_TOKEN")
ALERT_CHAT_ID = os.environ.get("ALERT_CHAT_ID")  # личный chat_id для алертов; если пусто — алерт только в лог
CHAT_ES = "@freerolls_es"
CHAT_EN = "@freerolls_en"

SHOW_PASSWORD = True          # публиковать пароль фрироллa в посте и на сайте
MAX_POSTS_PER_ROOM_PER_DAY = 1  # чтобы ежечасные фрироллы (CoinPoker Level Up) не заспамили канал
ALERT_AFTER_DAYS = 3

SENT_FILE = Path("sent_freerolls.json")
STATE_FILE = Path("state.json")
JSON_FILE = Path("freerolls.json")
MANUAL_FILE = Path("manual_freerolls.json")
IMAGES_DIR = Path(".")

BA_TZ = ZoneInfo("America/Argentina/Buenos_Aires")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

AFFILIATE_LINKS = {
    "coinpoker": "https://record.coinpokeraffiliates.com/_FpCPzGFIZLTUOsjNOfgKeWNd7ZgqdRLk/5070/",
    "pokerking": "https://record.pokerkingpartners.com/_FuOKDuCubKDUOsjNOfgKeWNd7ZgqdRLk/5070/",
    "redstar": "https://c.rsppartners.com/clickthrgh?btag=a_13233b_963l_99",
    "888poker": "https://ic.aff-handler.com/c/48676?sr=2025702",
    "acr": "https://go.wpnaffiliates.com/visit/?bta=236862&brand=americascardroom&afp=poffES",
    "ggpoker": "https://click.ggpartners.com/?serial=10665&creative_id=14177&anid=poffES",
    "bcpoker": "https://bc.poker/a/POFFES",
    "wpt": "https://tracking.wptpartners.com/visit/?bta=3&nci=5373&afp=2047",
}

PROMO_CODES = {
    "redstar": "POFFES",
    "bcpoker": "POFFES",
}

ROOM_NAMES = {
    "coinpoker": "CoinPoker",
    "pokerking": "PokerKing",
    "redstar": "RedStar Poker",
    "888poker": "888poker",
    "acr": "ACR Poker",
    "ggpoker": "GGPoker",
    "bcpoker": "BC Poker",
    "wpt": "WPT Global",
}

ROOM_IMAGES = {
    "coinpoker": "coinpoker.jpg",
    "pokerking": "pokerking.jpg",
    "redstar": "redstar.jpg",
    "888poker": "888poker.jpg",
    "acr": "acr.jpg",
    "ggpoker": "ggpoker.jpg",
    "bcpoker": "bcpoker.jpg",
    "wpt": "wpt.jpg",
}

# Фрироллы, куда наш игрок не попадёт или которые не фрироллы вовсе
EXCLUDE_PATTERNS = [
    r"not\s+freeroll",
    r"buy-?in\s*\$?\s*0?\.\d",
    r"only\s+for\s+\w+\s+players",
    r"japan",
    r"registrants",            # «доступно зарегистрированным по ссылке/коду другого аффилиата»
    r"depositors?\s+only",
    r"satellite",
]


# ---------- нормализация ----------

def room_key(room: str):
    r = (room or "").lower()
    if "coin" in r:
        return "coinpoker"
    if "king" in r:
        return "pokerking"
    if "redstar" in r or "red star" in r:
        return "redstar"
    if "888" in r:
        return "888poker"
    if r.startswith("acr") or "americas" in r:
        return "acr"
    if "ggpoker" in r or r.strip() == "gg" or "gg poker" in r:
        return "ggpoker"
    if "bc poker" in r or "bcpoker" in r or r.strip() == "bc":
        return "bcpoker"
    if "wpt" in r:
        return "wpt"
    return None


def is_excluded(*texts) -> bool:
    blob = " ".join(t or "" for t in texts).lower()
    return any(re.search(p, blob) for p in EXCLUDE_PATTERNS)


def make_item(room, title, prize, starts_at, password=None, source="", notes=""):
    """starts_at — aware datetime. Возвращает dict или None, если рум не наш или фриролл не подходит."""
    key = room_key(room)
    if not key or not title or not starts_at:
        return None
    if is_excluded(title, notes):
        return None
    pw = (password or "").strip()
    if pw.lower() in ("", "not required", "no password", "none", "-"):
        pw = None
    return {
        "key": key,
        "room": ROOM_NAMES[key],
        "title": re.sub(r"\s+", " ", title).strip(),
        "prize": (prize or "").strip() or None,
        "start": starts_at.astimezone(timezone.utc),
        "password": pw,
        "source": source,
    }


def item_id(it: dict) -> str:
    return f"{it['key']}|{it['title'].lower()}|{it['start'].strftime('%Y-%m-%dT%H:%M')}"


# ---------- источники ----------

def fetch(url: str) -> str:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


def parse_pokerpasswords(html: str) -> list:
    """JSON-LD Event: name, description («— free poker tournament at ROOM. Password: X. Prize pool: $N.»), startDate (UTC)."""
    soup = BeautifulSoup(html, "lxml")
    items = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text() or "")
        except Exception:
            continue
        for ev in data if isinstance(data, list) else [data]:
            if not isinstance(ev, dict) or ev.get("@type") != "Event":
                continue
            desc = ev.get("description") or ""
            room = re.search(r"tournament at (.+?)\.(?:\s|$)", desc)
            pw = re.search(r"Password:\s*([^.\s][^.]*?)\.(?:\s|$)", desc)
            prize = re.search(r"Prize pool:\s*([^.]+?(?:\.\d+)?)\.(?:\s|$)", desc)
            try:
                start = datetime.fromisoformat((ev.get("startDate") or "").replace("Z", "+00:00"))
            except ValueError:
                continue
            it = make_item(
                room.group(1) if room else "",
                ev.get("name"),
                prize.group(1) if prize else None,
                start,
                pw.group(1) if pw else None,
                source="pokerpasswords",
                notes=desc,
            )
            if it:
                items.append(it)
    return items


def parse_freerollpass(html: str) -> list:
    """<li class="row bg-list">: время + дата (в поясе страницы), рум, название, пароль, заметки."""
    soup = BeautifulSoup(html, "lxml")
    tz_name = None
    m = re.search(r">\s*([A-Z][A-Za-z_]+/[A-Za-z_]+(?:/[A-Za-z_]+)?)\s*</div>", html)
    if m:
        try:
            ZoneInfo(m.group(1))
            tz_name = m.group(1)
        except Exception:
            tz_name = None
    if not tz_name:
        print("freerollpass: не нашёл часовой пояс на странице — источник пропущен")
        return []
    tz = ZoneInfo(tz_name)

    items = []
    for li in soup.select("li.bg-list"):
        text = li.get_text(" ", strip=True)
        tm = re.search(r"\b(\d{1,2}:\d{2})\s+(\d{2}\.\d{2}\.\d{4})\b", text)
        room_el = li.select_one(".title-room")
        name_el = li.select_one(".fl-text-name")
        if not (tm and room_el and name_el):
            continue
        try:
            start = datetime.strptime(f"{tm.group(2)} {tm.group(1)}", "%d.%m.%Y %H:%M").replace(tzinfo=tz)
        except ValueError:
            continue
        prize_el = li.select_one(".c-yellow")
        pw_el = li.find(string=re.compile("Password"))
        pw = None
        if pw_el:
            badge = pw_el.find_parent().find_next(class_="fl-badge")
            pw = badge.get_text(strip=True) if badge else None
        notes = " ".join(d.get_text(" ", strip=True) for d in li.select(".d-table"))
        ribbon = " ".join(r.get_text(" ", strip=True) for r in li.select(".ribbon"))
        it = make_item(
            room_el.get_text(" ", strip=True),
            name_el.get_text(" ", strip=True),
            prize_el.get_text(strip=True) if prize_el else None,
            start,
            pw,
            source="freerollpass",
            notes=f"{notes} {ribbon}",
        )
        if it:
            items.append(it)
    return items


def load_manual() -> list:
    """manual_freerolls.json: [{"room": "PokerKing", "title": "...", "prize": "$100",
    "startsAt": "2026-12-05T20:00:00-03:00", "password": "abc"}]"""
    if not MANUAL_FILE.exists():
        return []
    try:
        rows = json.loads(MANUAL_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"manual_freerolls.json не читается: {e}")
        return []
    items = []
    for r in rows:
        try:
            start = datetime.fromisoformat(r["startsAt"])
            if start.tzinfo is None:
                start = start.replace(tzinfo=BA_TZ)
        except Exception:
            continue
        it = make_item(r.get("room"), r.get("title"), r.get("prize"), start, r.get("password"), source="manual")
        if it:
            items.append(it)
    return items


SOURCES = [
    ("pokerpasswords", "https://pokerpasswords.com/", parse_pokerpasswords),
    ("freerollpass", "https://freerollpass.com/", parse_freerollpass),
]


def collect() -> tuple:
    found, ok_sources = [], []
    for name, url, parser in SOURCES:
        try:
            items = parser(fetch(url))
            print(f"{name}: {len(items)} фрироллов по нашим румам")
            found += items
            ok_sources.append(name)
        except Exception as e:
            print(f"{name}: ошибка — {e}")
    manual = load_manual()
    print(f"manual: {len(manual)}")
    return found + manual, ok_sources


def dedupe(items: list) -> list:
    """Один и тот же фриролл из двух источников: тот же рум, то же время (±10 мин), похожее название."""
    out = []
    for it in sorted(items, key=lambda x: (x["source"] != "manual", x["start"])):
        dup = False
        for o in out:
            if o["key"] == it["key"] and abs((o["start"] - it["start"]).total_seconds()) <= 600:
                a, b = o["title"].lower(), it["title"].lower()
                if a == b or a in b or b in a:
                    if not o["password"] and it["password"]:
                        o["password"] = it["password"]
                    dup = True
                    break
        if not dup:
            out.append(it)
    return out


# ---------- состояние ----------

def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def save_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- вывод ----------

def save_site_json(actual: list):
    data = [{
        "room": it["room"],
        "title": it["title"],
        "prize": it["prize"],
        "startsAt": it["start"].astimezone(BA_TZ).isoformat(),
        "registerUrl": AFFILIATE_LINKS.get(it["key"], ""),
        "promoCode": PROMO_CODES.get(it["key"]),
        "password": it["password"] if SHOW_PASSWORD else None,
    } for it in actual]
    save_json(JSON_FILE, data)
    print(f"Сохранён {JSON_FILE}: {len(data)} фрироллов")


def format_message(it: dict, lang: str) -> str:
    link = AFFILIATE_LINKS.get(it["key"], "")
    promo = PROMO_CODES.get(it["key"])
    ba = it["start"].astimezone(BA_TZ)
    es = lang == "es"
    start = ba.strftime("%d.%m.%Y a las %H:%M (Buenos Aires)" if es else "%d.%m.%Y at %H:%M (Buenos Aires)")
    lines = [
        f"▶️ {'Sala' if es else 'Room'}: {it['room']}",
        f"✅ {'Nombre' if es else 'Name'}: {it['title']}",
        f"📆 {'Inicio' if es else 'Start'}: {start}",
    ]
    if it["prize"]:
        lines.append(f"💵 {'Premio' if es else 'Prize'}: {it['prize']}")
    if SHOW_PASSWORD and it["password"]:
        lines.append(f"🔐 {'Contraseña' if es else 'Password'}: {it['password']}")
    if promo:
        lines.append(f"🔑 {'Código' if es else 'Code'}: {promo}")
    lines.append("")
    label = "Enlace de registro" if es else "Registration link"
    lines.append(f'📎 <a href="{link}">{label}</a>' if link else f"📎 {label}")
    lines.append(f"#{it['room'].replace(' ', '')}")
    return "\n".join(lines)


def tg(method: str, data: dict, files=None):
    return requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", data=data, files=files, timeout=30)


def send_one(chat_id: str, text: str, image_path) -> bool:
    if image_path and image_path.exists():
        with open(image_path, "rb") as photo:
            r = tg("sendPhoto", {"chat_id": chat_id, "caption": text, "parse_mode": "HTML"}, {"photo": photo})
    else:
        r = tg("sendMessage", {"chat_id": chat_id, "text": text, "parse_mode": "HTML"})
    if r.status_code == 200:
        print(f"   ✅ {chat_id}")
        return True
    print(f"   ❌ {chat_id}: {r.status_code} — {r.text[:200]}")
    return False


def send_to_telegram(it: dict) -> bool:
    image = ROOM_IMAGES.get(it["key"])
    image_path = IMAGES_DIR / image if image else None
    ok_es = send_one(CHAT_ES, format_message(it, "es"), image_path)
    ok_en = send_one(CHAT_EN, format_message(it, "en"), image_path)
    return ok_es or ok_en


def check_alert(state: dict, actual: list, ok_sources: list, now: datetime):
    if actual:
        state["last_found_at"] = now.isoformat()
        state.pop("alert_sent_at", None)
        return
    last = state.get("last_found_at")
    last_dt = datetime.fromisoformat(last) if last else None
    if last_dt and now - last_dt < timedelta(days=ALERT_AFTER_DAYS):
        return
    if state.get("alert_sent_at"):
        return
    msg = (f"⚠️ Фрироллы: {ALERT_AFTER_DAYS}+ дня нет ни одного актуального фрироллa по нашим румам.\n"
           f"Рабочие источники: {', '.join(ok_sources) or 'ни одного'}.\n"
           f"Проверь сайты-источники или добавь фрироллы в manual_freerolls.json.")
    print(msg)
    if BOT_TOKEN and ALERT_CHAT_ID:
        tg("sendMessage", {"chat_id": ALERT_CHAT_ID, "text": msg})
    state["alert_sent_at"] = now.isoformat()


def main():
    now = datetime.now(timezone.utc)
    print(f"Запуск: {now.astimezone(BA_TZ).strftime('%d.%m.%Y %H:%M')} BA")

    items, ok_sources = collect()
    actual = sorted((it for it in dedupe(items) if it["start"] > now), key=lambda x: x["start"])
    print(f"Актуальных: {len(actual)}")
    save_site_json(actual)

    state = load_json(STATE_FILE, {})
    check_alert(state, actual, ok_sources, now)

    sent_raw = load_json(SENT_FILE, [])
    sent = set(sent_raw)
    posted_today = state.get("posted_today", {})
    today = now.astimezone(BA_TZ).strftime("%Y-%m-%d")
    if posted_today.get("date") != today:
        posted_today = {"date": today, "rooms": {}}

    candidates = [it for it in actual
                  if item_id(it) not in sent
                  and posted_today["rooms"].get(it["key"], 0) < MAX_POSTS_PER_ROOM_PER_DAY]
    print(f"Новых для TG: {len(candidates)}")

    if candidates and BOT_TOKEN:
        it = candidates[0]
        print(f"Отправляю: [{it['room']}] {it['title']} ({it['source']})")
        if send_to_telegram(it):
            sent.add(item_id(it))
            posted_today["rooms"][it["key"]] = posted_today["rooms"].get(it["key"], 0) + 1
            save_json(SENT_FILE, sorted(sent))
    elif candidates:
        print("BOT_TOKEN не задан — в TG не отправляю")

    state["posted_today"] = posted_today
    save_json(STATE_FILE, state)


if __name__ == "__main__":
    main()
