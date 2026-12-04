# antisemitism-monitor-engine

Код монитора антисемитизма БФ «Слава України» (некоммерческий модуль). Данные — в приватном репозитории `antisemitism-monitor-data-`, сбор запускается оттуда.

- `monitor/lexicon.py` — словарь маркеров UA/RU (v1, из ручной разметки ветки о ханукии на Майдане, декабрь 2026) и классификация поста: A_candidate / B_review / mention / israel_only.
- `monitor/collect.py` — сбор публичных Telegram-каналов через веб-версию `t.me/s/<канал>` без аккаунта и ключей.
- `monitor/youtube.py` — комментарии YouTube через официальный YouTube Data API v3 (секрет `YOUTUBE_API_KEY` в data-репо); запросы — `queries_youtube.txt`. Имена авторов комментариев не сохраняются.
- `channels.csv` — список каналов (группы destructive / mainstream). Имена каналов проверяются при первом запуске: см. `status/channels.csv` в data-репо.
- `tests/test_lexicon.py` — сверка словаря с ручной разметкой.

Определение: рабочее определение антисемитизма IHRA. Хранятся только публичные посты каналов, для YouTube — текст комментария без имени автора.
