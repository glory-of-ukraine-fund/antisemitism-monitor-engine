"""Сбор публичных Telegram-каналов через веб-версию t.me/s/<канал> (без аккаунта и API-ключей).

Запуск:  python3 -m monitor.collect --channels channels.csv --out <папка data-репо> [--days 3]
Пишет:
  daily/YYYY/YYYY-MM-DD.csv  — посты, где словарь что-то нашёл (кроме category=none)
  status/channels.csv        — по каждому каналу: доступен ли, сколько постов просмотрено, сколько находок
  status/latest.md           — короткая сводка последнего запуска
Хранит только публичные посты каналов (не комментарии частных лиц), отрывок текста до 300 символов.
"""
import argparse, csv, datetime as dt, html, os, re, sys, time, urllib.request, urllib.error

from monitor.lexicon import classify

UA = "Mozilla/5.0 (compatible; glory-of-ukraine-fund-monitor/0.1; research)"
MSG_RX = re.compile(r'<div class="tgme_widget_message_wrap.*?(?=<div class="tgme_widget_message_wrap|\Z)', re.S)
POST_RX = re.compile(r'data-post="([^"/]+)/(\d+)"')
TEXT_RX = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
TIME_RX = re.compile(r'<time[^>]*datetime="([^"]+)"')
VIEWS_RX = re.compile(r'<span class="tgme_widget_message_views">([^<]+)</span>')
TAG_RX = re.compile(r"<[^>]+>")


def fetch(url, tries=3):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (404, 403):
                return e.code, ""
        except Exception:
            pass
        time.sleep(2 * (k + 1))
    return 0, ""


def clean(s):
    s = re.sub(r"<br\s*/?>", "\n", s)
    return html.unescape(TAG_RX.sub("", s)).strip()


def views(v):
    v = v.strip().upper()
    mult = 1000 if v.endswith("K") else 1_000_000 if v.endswith("M") else 1
    try:
        return int(float(v.rstrip("KM")) * mult)
    except ValueError:
        return ""


def parse(page):
    for block in MSG_RX.findall(page):
        p = POST_RX.search(block)
        t = TIME_RX.search(block)
        if not p or not t:
            continue
        txt = TEXT_RX.search(block)
        vw = VIEWS_RX.search(block)
        yield {
            "channel": p.group(1), "post_id": int(p.group(2)),
            "datetime": t.group(1), "text": clean(txt.group(1)) if txt else "",
            "views": views(vw.group(1)) if vw else "",
        }


def channel_posts(name, since, max_pages=15):
    """Листаем назад, пока посты новее `since` (UTC)."""
    url = f"https://t.me/s/{name}"
    status, page = fetch(url)
    if status != 200 or "tgme_widget_message" not in page:
        return status or "error", []
    out, pages = [], 0
    while page and pages < max_pages:
        posts = list(parse(page))
        if not posts:
            break
        out += posts
        oldest = min(posts, key=lambda x: x["post_id"])
        if dt.datetime.fromisoformat(oldest["datetime"]).astimezone(dt.timezone.utc) < since:
            break
        pages += 1
        time.sleep(1.5)
        status, page = fetch(f"{url}?before={oldest['post_id']}")
    out = [p for p in out if dt.datetime.fromisoformat(p["datetime"]).astimezone(dt.timezone.utc) >= since]
    uniq = {p["post_id"]: p for p in out}
    return "ok", sorted(uniq.values(), key=lambda x: x["post_id"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channels", default="channels.csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=2)
    a = ap.parse_args()

    now = dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(days=a.days)
    chans = [r for r in csv.DictReader(open(a.channels, encoding="utf-8")) if r.get("username")]

    rows_by_day, status_rows, scanned = {}, [], set()
    for c in chans:
        st, posts = channel_posts(c["username"].strip().lstrip("@"), since)
        hits = 0
        for p in posts:
            scanned.add((p["channel"], str(p["post_id"])))
            rows_by_day.setdefault(p["datetime"][:10], [])
            r = classify(p["text"])
            if r["category"] == "none":
                continue
            hits += r["category"] in ("A_candidate", "B_review")
            day = p["datetime"][:10]
            rows_by_day.setdefault(day, []).append({
                "date": day, "datetime": p["datetime"], "channel": p["channel"],
                "group": c.get("group", ""), "post_id": p["post_id"],
                "url": f"https://t.me/{p['channel']}/{p['post_id']}", "views": p["views"],
                "category": r["category"], "jewish": "|".join(r["jewish"]), "slur": "|".join(r["slur"]),
                "trope": "|".join(r["trope"]), "about": "|".join(r["about"]), "israel": "|".join(r["israel"]),
                "excerpt": p["text"][:300].replace("\n", " "),
                "human_label": "",
            })
        status_rows.append({"username": c["username"], "name": c.get("name", ""), "group": c.get("group", ""),
                            "status": st, "posts_scanned": len(posts), "A_or_B": hits,
                            "checked_utc": now.strftime("%Y-%m-%d %H:%M")})
        print(f"{c['username']:28} {st!s:6} posts={len(posts):4} A/B={hits}", flush=True)

    fields = ["date", "datetime", "channel", "group", "post_id", "url", "views", "category",
              "jewish", "slur", "trope", "about", "israel", "excerpt", "human_label"]
    for day, rows in rows_by_day.items():
        if not rows and not os.path.exists(os.path.join(a.out, "daily", day[:4], f"{day}.csv")):
            continue
        path = os.path.join(a.out, "daily", day[:4], f"{day}.csv")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        old = {}
        if os.path.exists(path):  # сохраняем ручную разметку при повторном запуске
            for r in csv.DictReader(open(path, encoding="utf-8")):
                key = (r["channel"], r["post_id"])
                # пост пересмотрен в этом запуске и больше не находка (правка словаря) — убираем,
                # если человек его ещё не разметил
                if key in scanned and not r.get("human_label"):
                    continue
                old[key] = r
        for r in rows:
            prev = old.get((r["channel"], str(r["post_id"])))
            if prev:
                r["human_label"] = prev.get("human_label", "")
            old[(r["channel"], str(r["post_id"]))] = r
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(sorted(old.values(), key=lambda x: (x["channel"], int(x["post_id"]))))

    os.makedirs(os.path.join(a.out, "status"), exist_ok=True)
    with open(os.path.join(a.out, "status", "channels.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(status_rows[0].keys()))
        w.writeheader(); w.writerows(status_rows)

    allrows = [r for rs in rows_by_day.values() for r in rs]
    cnt = lambda k: sum(1 for r in allrows if r["category"] == k)
    okc = sum(1 for s in status_rows if s["status"] == "ok")
    md = [f"# Монитор антисемитизма — последний запуск {now:%Y-%m-%d %H:%M} UTC", "",
          f"Окно: последние {a.days} дн. Каналов доступно: {okc} из {len(status_rows)}. "
          f"Постов просмотрено: {sum(s['posts_scanned'] for s in status_rows)}.", "",
          "| Категория | Постов |", "|---|---|",
          f"| A_candidate (антисемитский мотив, проверить) | {cnt('A_candidate')} |",
          f"| B_review (мотив + слова «антисемитизм», проверить) | {cnt('B_review')} |",
          f"| mention (упоминание евреев без мотива) | {cnt('mention')} |",
          f"| israel_only | {cnt('israel_only')} |", "",
          "Кандидаты — не выводы. Каждый A/B размечает человек в колонке human_label (A/B/C/D/N).", "",
          "## Каналы", "| Канал | Статус | Постов | A/B |", "|---|---|---|---|"]
    md += [f"| {s['username']} | {s['status']} | {s['posts_scanned']} | {s['A_or_B']} |" for s in status_rows]
    open(os.path.join(a.out, "status", "latest.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    if okc == 0:
        print("Ни один канал не доступен", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
