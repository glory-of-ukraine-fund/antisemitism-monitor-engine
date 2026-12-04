"""Комментарии YouTube через официальный YouTube Data API v3 (ключ в секрете YOUTUBE_API_KEY).

Запуск: YOUTUBE_API_KEY=... python3 -m monitor.youtube --out <data-репо> [--days 7]
Шаги: поиск свежих видео по запросам (queries_youtube.txt) → статистика видео → комментарии верхнего уровня
→ классификация. Если в названии/описании видео есть еврейская тема, комментарии оцениваются с контекстом
(«Окупація.» под видео о ханукии = мотив).
Пишет:
  daily/YYYY/YYYY-MM-DD-youtube.csv — комментарии-находки (по дате комментария), без имён авторов
  status/youtube_videos.csv          — по каждому видео: сколько комментариев, сколько A, лайки A
  status/youtube.md                  — сводка запуска
Квота: поиск ~1 вызов на запрос (отдельный лимит 100/сутки), остальное — по 1 единице из 10 000/сутки.
"""
import argparse, csv, datetime as dt, json, os, sys, time, urllib.parse, urllib.request, urllib.error

from monitor.lexicon import classify, find, JEWISH

API = "https://www.googleapis.com/youtube/v3/"
FIELDS = ["date", "published", "video_id", "video_title", "channel_title", "comment_id", "url", "likes",
          "replies", "context", "category", "jewish", "slur", "trope", "about", "israel", "excerpt", "human_label"]


def call(method, key, **params):
    params["key"] = key
    url = API + method + "?" + urllib.parse.urlencode(params)
    for k in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 403 and ("commentsDisabled" in body or "forbidden" in body):
                return {"error": "comments_disabled"}
            if e.code == 403 and "quotaExceeded" in body:
                raise SystemExit("Квота YouTube API на сегодня исчерпана")
            if e.code in (400, 401, 403, 404):
                return {"error": f"{e.code}: {body[:200]}"}
        except Exception:
            pass
        time.sleep(2 * (k + 1))
    return {"error": "network"}


def search(key, q, since, n=25):
    r = call("search", key, part="snippet", type="video", q=q, maxResults=n, order="relevance",
             publishedAfter=since.strftime("%Y-%m-%dT%H:%M:%SZ"), regionCode="UA")
    if "error" in r:
        print(f"search '{q}': {r['error']}", file=sys.stderr)
        return []
    return [it["id"]["videoId"] for it in r.get("items", [])]


def videos(key, ids):
    out = {}
    for i in range(0, len(ids), 50):
        r = call("videos", key, part="snippet,statistics", id=",".join(ids[i:i + 50]))
        for it in r.get("items", []):
            sn, st = it["snippet"], it.get("statistics", {})
            out[it["id"]] = {"title": sn["title"], "channel": sn["channelTitle"],
                             "text": sn["title"] + " " + sn.get("description", "")[:1000],
                             "published": sn["publishedAt"], "views": int(st.get("viewCount", 0)),
                             "comments": int(st.get("commentCount", 0)) if "commentCount" in st else 0}
    return out


def comments(key, vid, max_pages=5):
    out, token = [], None
    for _ in range(max_pages):
        p = dict(part="snippet", videoId=vid, maxResults=100, order="relevance", textFormat="plainText")
        if token:
            p["pageToken"] = token
        r = call("commentThreads", key, **p)
        if "error" in r:
            return out, r["error"]
        for it in r.get("items", []):
            c = it["snippet"]["topLevelComment"]["snippet"]
            out.append({"id": it["snippet"]["topLevelComment"]["id"], "text": c.get("textDisplay", ""),
                        "likes": c.get("likeCount", 0), "published": c.get("publishedAt", ""),
                        "replies": it["snippet"].get("totalReplyCount", 0)})
        token = r.get("nextPageToken")
        if not token:
            break
    return out, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--queries", default="queries_youtube.txt")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--max-videos", type=int, default=60)
    a = ap.parse_args()
    key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not key:
        print("YOUTUBE_API_KEY не задан — YouTube пропущен")
        return

    now = dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(days=a.days)
    queries = [l.strip() for l in open(a.queries, encoding="utf-8") if l.strip() and not l.startswith("#")]
    ids = []
    for q in queries:
        for v in search(key, q, since):
            if v not in ids:
                ids.append(v)
    meta = videos(key, ids)
    ids = sorted(meta, key=lambda v: -meta[v]["comments"])[:a.max_videos]

    rows, vstats = [], []
    for vid in ids:
        m = meta[vid]
        ctx = bool(find(JEWISH, m["text"]))
        cs, st = comments(key, vid)
        cat_n, a_likes, about_n = {}, 0, 0
        for c in cs:
            r = classify(c["text"], context_jewish=ctx)
            cat_n[r["category"]] = cat_n.get(r["category"], 0) + 1
            if r["about"]:
                about_n += 1
            if r["category"] == "A_candidate":
                a_likes += int(c["likes"])
            if r["category"] in ("none",) or (r["category"] == "israel_only" and not ctx):
                continue
            rows.append({
                "date": c["published"][:10], "published": c["published"], "video_id": vid,
                "video_title": m["title"][:150], "channel_title": m["channel"], "comment_id": c["id"],
                "url": f"https://www.youtube.com/watch?v={vid}&lc={c['id']}", "likes": c["likes"],
                "replies": c["replies"], "context": int(ctx), "category": r["category"],
                "jewish": "|".join(r["jewish"]), "slur": "|".join(r["slur"]), "trope": "|".join(r["trope"]),
                "about": "|".join(r["about"]), "israel": "|".join(r["israel"]),
                "excerpt": c["text"][:300].replace("\n", " "), "human_label": "",
            })
        vstats.append({"video_id": vid, "title": m["title"][:120], "channel": m["channel"],
                       "published": m["published"][:10], "views": m["views"], "context_jewish": int(ctx),
                       "status": st, "comments_scanned": len(cs), "A": cat_n.get("A_candidate", 0),
                       "B": cat_n.get("B_review", 0), "mention": cat_n.get("mention", 0),
                       "about_antisemitism": about_n, "A_likes": a_likes,
                       "checked_utc": now.strftime("%Y-%m-%d %H:%M")})
        print(f"{vid} ctx={int(ctx)} {st:6} comments={len(cs):4} A={cat_n.get('A_candidate', 0)} | {m['title'][:60]}", flush=True)

    # дневные файлы с сохранением ручной разметки
    by_day = {}
    for r in rows:
        by_day.setdefault(r["date"], []).append(r)
    for day, rs in by_day.items():
        path = os.path.join(a.out, "daily", day[:4], f"{day}-youtube.csv")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        old = {}
        if os.path.exists(path):
            for r in csv.DictReader(open(path, encoding="utf-8")):
                old[r["comment_id"]] = r
        for r in rs:
            if r["comment_id"] in old:
                r["human_label"] = old[r["comment_id"]].get("human_label", "")
            old[r["comment_id"]] = r
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(sorted(old.values(), key=lambda x: (x["video_id"], x["published"])))

    os.makedirs(os.path.join(a.out, "status"), exist_ok=True)
    if vstats:
        with open(os.path.join(a.out, "status", "youtube_videos.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(vstats[0].keys()))
            w.writeheader(); w.writerows(vstats)
    tot = sum(v["comments_scanned"] for v in vstats)
    A = sum(v["A"] for v in vstats)
    md = [f"# YouTube — последний запуск {now:%Y-%m-%d %H:%M} UTC", "",
          f"Видео за {a.days} дн. по {len(queries)} запросам: {len(vstats)}; комментариев просмотрено: {tot}; "
          f"A-кандидатов: {A}; B: {sum(v['B'] for v in vstats)}; упоминаний: {sum(v['mention'] for v in vstats)}.", "",
          "Кандидаты — не выводы: разметка человеком в колонке human_label.", "",
          "## Видео с наибольшим числом A", "| Видео | Канал | Комм. | A | Лайки A | Контекст |", "|---|---|---|---|---|---|"]
    for v in sorted(vstats, key=lambda x: -x["A"])[:15]:
        md.append(f"| [{v['title'][:60]}](https://www.youtube.com/watch?v={v['video_id']}) | {v['channel']} | "
                  f"{v['comments_scanned']} | {v['A']} | {v['A_likes']} | {'да' if v['context_jewish'] else 'нет'} |")
    open(os.path.join(a.out, "status", "youtube.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
