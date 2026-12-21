# main.py
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import feedparser
import requests
from bs4 import BeautifulSoup

from config import MAX_CANDIDATES, RSS_FEEDS, SCORING_DIMENSIONS, USER_PROFILE

SENT_FILE = Path("sent_urls.txt")
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash-lite")
TG_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TG_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]


def normalize_url(url: str) -> str:
    """去掉 query 参数和锚点，避免同一篇文章因追踪参数重复推送。"""
    parts = urlsplit(url.strip())
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def load_sent_urls() -> set[str]:
    if not SENT_FILE.exists():
        return set()
    lines = SENT_FILE.read_text(encoding="utf-8").splitlines()
    return {
        normalize_url(line)
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    }


def save_sent_url(url: str) -> None:
    norm = normalize_url(url)
    with SENT_FILE.open("a", encoding="utf-8") as f:
        f.write(f"{norm}\n")


def clean_html(text: str) -> str:
    soup = BeautifulSoup(text or "", "html.parser")
    return re.sub(r"\s+", " ", soup.get_text(" ")).strip()


def fetch_candidates(sent_urls: set[str]) -> list[dict]:
    """阶段 1 & 2：抓源 + 去重。"""
    candidates = []
    seen_in_run = set()

    for feed_info in RSS_FEEDS:
        feed = feedparser.parse(feed_info["url"])
        for entry in feed.entries[:6]:
            raw_url = entry.get("link", "")
            if not raw_url:
                continue
            norm_url = normalize_url(raw_url)
            if norm_url in sent_urls or norm_url in seen_in_run:
                continue
            seen_in_run.add(norm_url)

            candidates.append(
                {
                    "source": feed_info["name"],
                    "title": clean_html(entry.get("title", "")),
                    "url": norm_url,
                    "summary": clean_html(entry.get("summary", ""))[:500],
                }
            )
            if len(candidates) >= MAX_CANDIDATES:
                return candidates

    return candidates


def fetch_article_text(url: str, fallback_summary: str) -> str:
    """尽量抓到文章正文，失败时退回 RSS 摘要。"""
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; DailyEnglishBot/1.0)"},
            timeout=15,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        paragraphs = [
            p.get_text(" ", strip=True)
            for p in soup.find_all("p")
            if len(p.get_text(strip=True)) > 40
        ]
        text = "\n\n".join(paragraphs)
        if len(text) >= 400:
            return text[:4500]
    except Exception as e:
        print(f"抓取正文失败，使用摘要兜底: {e}")
    return fallback_summary


def call_gemini(prompt: str, json_mode: bool = False) -> str:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    )
    generation_config = {"temperature": 0.4}
    if json_mode:
        generation_config["responseMimeType"] = "application/json"

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": generation_config,
    }
    resp = requests.post(url, json=payload, timeout=90)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def score_and_pick_best(candidates: list[dict]) -> tuple[dict, float, dict]:
    """用 Gemini 对每个维度打 1-10 分，Python 按权重计算总分并选出最高分。"""
    dim_desc = "\n".join(
        f"- {k}（权重 {v['weight']}）：{v['desc']}"
        for k, v in SCORING_DIMENSIONS.items()
    )
    items_text = "\n".join(
        f"[{i}] 来源: {c['source']} | 标题: {c['title']} | 摘要: {c['summary']}"
        for i, c in enumerate(candidates)
    )
    dim_keys = ", ".join(f'"{k}": 1-10的整数' for k in SCORING_DIMENSIONS)

    prompt = f"""你是一位严格的英语阅读主编。请根据以下维度，给每篇候选文章独立打分（1 到 10 的整数）。

评分维度：
{dim_desc}

候选文章：
{items_text}

请严格返回 JSON 对象，格式如下（不要包含多余说明）：
{{
  "results": [
    {{
      "index": 0,
      "scores": {{{dim_keys}}},
      "reason": "不超过40字的推荐或扣分理由"
    }}
  ]
}}"""

    raw = call_gemini(prompt, json_mode=True)
    parsed = json.loads(raw)["results"]

    best_entry = None
    best_total = -1.0
    best_detail = {}

    for item in parsed:
        idx = int(item["index"])
        if idx < 0 or idx >= len(candidates):
            continue
        scores = item.get("scores", {})
        total = sum(
            float(scores.get(k, 0)) * meta["weight"]
            for k, meta in SCORING_DIMENSIONS.items()
        )
        if total > best_total:
            best_total = total
            best_entry = candidates[idx]
            best_detail = {"scores": scores, "reason": item.get("reason", "")}

    if best_entry is None:
        raise RuntimeError("评分结果为空，未能选出文章。")

    return best_entry, round(best_total, 2), best_detail


def generate_study_pack(article: dict, total_score: float, detail: dict, body_text: str) -> str:
    """阶段 3：调用 Gemini 生成精读卡片。"""
    score_line = " | ".join(
        f"{k}: {v}" for k, v in detail["scores"].items()
    )

    prompt = f"""请把下面这篇英语文章加工成一份适合 Telegram 阅读的「每日英语精读卡片」。
目标读者水平：{USER_PROFILE['target_level']}

文章信息：
- 来源：{article['source']}
- 标题：{article['title']}
- 链接：{article['url']}
- 加权总分：{total_score}/10（{score_line}）
- 入选理由：{detail['reason']}

正文/摘要：
{body_text}

请用纯文本 + 简洁 Emoji 排版（不要使用复杂的 Markdown 表格或 # 号标题），严格包含以下 5 部分：
1. 【今日推荐】标题、来源、综合评分、一句话中文推荐语
2. 【核心主旨】2-3 句中文总结 + 1 段简化改写的英文摘要（贴合目标水平，约 120-160 词）
3. 【高频生词与表达】精选 5-6 个最值得学的词/短语：单词 | 词性 | 中文释义 | 一句实用例句
4. 【长难句拆解】从原文挑 2 句最有亮点的（若原文不足则挑最有代表性的句子），分别给出：原句 -> 结构简单拆解 -> 地道中文译文
5. 【思考题】1 个简短英文问题，鼓励读者用 2 句话回复练习输出

最后一行附上原文链接：{article['url']}"""

    return call_gemini(prompt, json_mode=False).strip()


def send_telegram(text: str) -> None:
    """阶段 4：推送到 Telegram（自动按 3800 字符分片，避免超长报错）。"""
    api_url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    max_len = 3800
    chunks = [text[i : i + max_len] for i in range(0, len(text), max_len)]

    for chunk in chunks:
        resp = requests.post(
            api_url,
            json={
                "chat_id": TG_CHAT_ID,
                "text": chunk,
                "disable_web_page_preview": False,
            },
            timeout=30,
        )
        resp.raise_for_status()


def main() -> None:
    sent_urls = load_sent_urls()
    candidates = fetch_candidates(sent_urls)

    if not candidates:
        print("没有发现新的未推送文章，直接退出。")
        return

    best_article, total_score, detail = score_and_pick_best(candidates)
    print(f"选中文章: {best_article['title']} (总分: {total_score})")

    body_text = fetch_article_text(best_article["url"], best_article["summary"])
    study_pack = generate_study_pack(best_article, total_score, detail, body_text)

    send_telegram(study_pack)
    save_sent_url(best_article["url"])
    print("推送成功，已写入 sent_urls.txt。")


if __name__ == "__main__":
    main()
