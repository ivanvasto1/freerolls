# Фрироллы Pokeroff

GitHub Action (`.github/workflows/post.yml`) раз в ~20 минут запускает `bot.py`:

1. Собирает фрироллы по нашим румам (CoinPoker, PokerKing, RedStar, 888poker, ACR, GGPoker, BC Poker, WPT Global):
   - pokerpasswords.com — основной источник (время в UTC);
   - freerollpass.com — запасной (часовой пояс берётся со страницы);
   - `manual_freerolls.json` — фрироллы, которые команда вносит руками.
2. Отсекает то, куда наш игрок не попадёт: «только для игроков страны X», «для зарегистрированных по ссылке другого аффилиата», бай-ин, сателлиты.
3. Пишет `freerolls.json` — его читает страница pokeroff.vip/freerolls.
4. Публикует один новый фриролл за запуск в @freerolls_es и @freerolls_en, не больше 1 поста на рум в день.
5. Если 3 дня нет ни одного актуального фрироллa, шлёт алерт в Telegram на `ALERT_CHAT_ID` (секрет репозитория).

## Как добавить фриролл вручную

Открой `manual_freerolls.json` на GitHub → карандаш → добавь объект в список → Commit:

```json
[
  {
    "room": "PokerKing",
    "title": "Pokeroff Weekly Freeroll",
    "prize": "$100",
    "startsAt": "2026-12-05T20:00:00-03:00",
    "password": "pokeroff"
  }
]
```

`startsAt` — дата и время с часовым поясом (`-03:00` — Буэнос-Айрес). Без пояса время считается буэнос-айресским. `password` можно не указывать.

## Настройки в начале `bot.py`

- `SHOW_PASSWORD` — публиковать ли пароль в посте и на сайте.
- `MAX_POSTS_PER_ROOM_PER_DAY` — лимит постов на рум в сутки.
- `ALERT_AFTER_DAYS` — через сколько дней тишины слать алерт.
