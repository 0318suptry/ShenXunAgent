"""联网搜索：真的去搜、真的去读网页正文。

为什么要三引擎轮询 + 打分：在国内网络里，Bing 对中文多词查询会退化成只匹配第一个字
（实测“我的世界 基岩版”会返回“我（汉语汉字）”的百科），百度抓几次就会给反爬壳页，
搜狗一会儿就给验证码。所以这里不迷信单一引擎：
  百度（新鲜请求 + 退避重试）→ 360 → 搜狗移动版 → Bing RSS 兜底，
每个引擎的结果都按“查询词覆盖率”打分，取分高的那份，明显跑偏的直接丢掉。

支持真实跳转链还原（百度/搜狗的 link?url= 会跟到最终地址），再抽正文给模型用。
不依赖任何付费 API，也不需要 Key。
"""
from __future__ import annotations

import html
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEAD = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
}
SKIP_HOSTS = ("bing.com", "microsoft.com", "go.microsoft.com", "so.com", "sogou.com", "baidu.com/link")

_CACHE: Dict[str, Tuple[float, List[Dict[str, str]]]] = {}
CACHE_SEC = 600


def _clean(s: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _is_zh(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _tokens(query: str) -> List[str]:
    """中文按 2 字滑窗切，英文按空格切；用来给结果打分。"""
    q = query.strip()
    if _is_zh(q):
        parts = [p for p in re.split(r"[\s,，。、]+", q) if p]
        grams = []
        for p in parts:
            if len(p) <= 2:
                grams.append(p)
            else:
                grams += [p[i:i + 2] for i in range(0, len(p) - 1, 2)]
        return grams[:12]
    return [w for w in re.split(r"\W+", q.lower()) if len(w) > 1][:8]


def _score(query: str, items: List[Dict[str, str]]) -> float:
    """结果与查询的相关度：标题/摘要里命中的词元比例。"""
    if not items:
        return 0.0
    grams = _tokens(query)
    if not grams:
        return 0.0
    hits = 0
    for g in grams:
        for it in items:
            blob = (it.get("title", "") + " " + it.get("snippet", "")).lower()
            if g.lower() in blob:
                hits += 1
                break
    return hits / len(grams)


# ---------------------------------------------------------------- 各引擎
def _baidu(query: str, count: int) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for attempt in range(2):
        try:
            r = requests.get("https://www.baidu.com/s", params={"wd": query},
                             headers=HEAD, timeout=12)
            if len(r.text) < 20000:     # 反爬壳页，等一会儿再试
                time.sleep(1.2)
                continue
            seen = set()
            for m in re.finditer(r'<h3[^>]*>\s*<a[^>]+href="(http[^"]+)"[^>]*>(.*?)</a>', r.text, re.S):
                url, title = html.unescape(m.group(1)), _clean(m.group(2))
                key = parse_qs(urlparse(url).query).get("url", [url])[0]
                if not title or key in seen:
                    continue
                seen.add(key)
                tail = r.text[m.end(): m.end() + 2500]
                m_snip = re.search(r'class="[^"]*(?:c-abstract|content-right|summary-text)[^"]*"[^>]*>(.*?)</', tail, re.S)
                out.append({"title": title[:120], "url": url,
                            "snippet": _clean(m_snip.group(1))[:240] if m_snip else ""})
                if len(out) >= count:
                    break
            if out:
                return out
        except Exception:
            time.sleep(0.8)
    return out


def _so360(query: str, count: int) -> List[Dict[str, str]]:
    r = requests.get("https://www.so.com/s", params={"q": query}, headers=HEAD, timeout=12)
    if len(r.text) < 20000:
        return []
    out: List[Dict[str, str]] = []
    seen = set()
    for m in re.finditer(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"(.*?)</a>', r.text, re.S):
        href, rest = m.group(1), m.group(2)
        md = re.search(r'data-mdurl="([^"]+)"', rest)
        url = html.unescape(md.group(1)) if md else html.unescape(href)
        if "so.com/link" in url:
            continue          # 360 的跳转链没带真地址，跟不到正文
        m_title = re.search(r"<em>(.*?)</em>", rest, re.S) or re.search(r">(.*?)<", rest, re.S)
        title = _clean(m_title.group(1)) if m_title else ""
        if not title or url in seen:
            continue
        seen.add(url)
        tail = r.text[m.end(): m.end() + 1500]
        m_snip = re.search(r'class="res-desc[^"]*"[^>]*>(.*?)</', tail, re.S)
        out.append({"title": title[:120], "url": url,
                    "snippet": _clean(m_snip.group(1))[:240] if m_snip else ""})
        if len(out) >= count:
            break
    return out


def _bing_rss(query: str, count: int) -> List[Dict[str, str]]:
    r = requests.get("https://cn.bing.com/search", params={"q": query, "format": "rss"},
                     headers=HEAD, timeout=12)
    out: List[Dict[str, str]] = []
    for it in re.findall(r"<item>(.*?)</item>", r.text, re.S):
        m_t = re.search(r"<title>(.*?)</title>", it, re.S)
        m_u = re.search(r"<link>(.*?)</link>", it, re.S)
        m_d = re.search(r"<description>(.*?)</description>", it, re.S)
        if not m_t or not m_u:
            continue
        url = html.unescape(m_u.group(1))
        if any(h in url for h in SKIP_HOSTS):
            continue
        out.append({"title": html.unescape(_clean(m_t.group(1)))[:120], "url": url,
                    "snippet": _clean(m_d.group(1))[:240] if m_d else ""})
        if len(out) >= count:
            break
    return out


# ---------------------------------------------------------------- 对外
def search(query: str, count: int = 6) -> List[Dict[str, str]]:
    key = f"{query}|{count}"
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]

    engines = (_so360, _baidu, _bing_rss) if _is_zh(query) else (_bing_rss, _so360, _baidu)
    best: List[Dict[str, str]] = []
    best_score = 0.0
    for fn in engines:
        try:
            items = fn(query, count)
        except Exception:
            continue
        if not items:
            continue
        sc = _score(query, items)
        if sc > best_score + 1e-6:
            best, best_score = items, sc
        if sc >= 0.6:            # 够相关就别再折腾别的引擎
            break
    best = _diversify(best, count)
    _CACHE[key] = (time.time(), best)
    return best


def _diversify(items: List[Dict[str, str]], count: int) -> List[Dict[str, str]]:
    """同域名最多留 2 条，免得五条都是同一家天气站的镜像。"""
    out: List[Dict[str, str]] = []
    per: Dict[str, int] = {}
    for it in items:
        host = urlparse(it.get("url", "")).netloc.lower().replace("www.", "")
        if per.get(host, 0) >= 2:
            continue
        per[host] = per.get(host, 0) + 1
        out.append(it)
        if len(out) >= count:
            break
    return out


def fetch_page(url: str, max_chars: int = 2600) -> Tuple[str, str]:
    """抓正文，返回 (最终真实地址, 正文)。跟跳转（百度的 link?url= 也能还原）。"""
    try:
        r = requests.get(url, headers=HEAD, timeout=12, allow_redirects=True)
        if r.status_code >= 400:
            return url, ""
        ctype = (r.headers.get("Content-Type") or "").lower()
        if any(x in ctype for x in ("pdf", "image/", "video/", "octet-stream")):
            return r.url, ""
        r.encoding = r.apparent_encoding or r.encoding
        text = _clean(r.text)
        if len(text) < 120:
            return r.url, ""
        return r.url, text[:max_chars]
    except Exception:
        return url, ""


def gather(query: str, count: int = 5, pages: int = 3, char_budget: int = 6000) -> Dict[str, Any]:
    results = search(query, count=count)
    got: List[Dict[str, str]] = []
    budget = char_budget
    for it in results[:pages]:
        if budget <= 200:
            break
        real_url, text = fetch_page(it["url"], max_chars=min(2600, budget))
        if not text:
            continue
        it["url"] = real_url or it["url"]
        got.append({"title": it["title"], "url": it["url"], "text": text})
        budget -= len(text)
    return {"query": query, "results": results, "pages": got, "at": time.strftime("%Y-%m-%d %H:%M")}


def to_context(g: Dict[str, Any]) -> str:
    if not g or not g.get("results"):
        return ""
    lines = [f"以下是刚刚联网检索到的资料（检索时间 {g['at']}，请以此为准，不要编造）："]
    for i, it in enumerate(g["results"], 1):
        lines.append(f"[{i}] {it['title']}\n    链接：{it['url']}\n    摘要：{it.get('snippet') or '—'}")
    if g.get("pages"):
        lines.append("\n其中几篇的正文节选：")
        for pg in g["pages"]:
            lines.append(f"（{pg['title']}）\n{pg['text']}")
    lines.append("\n回答时请在用到资料的地方标 [1][2] 这样的编号，并在最后用「来源」列出来。")
    return "\n".join(lines)


def brief(g: Dict[str, Any]) -> str:
    if not g or not g.get("results"):
        return "联网搜索没有拿到结果"
    n, m = len(g["results"]), len(g.get("pages") or [])
    head = g["results"][0]["title"][:40]
    return f"联网搜索「{g['query']}」：{n} 条结果，已读 {m} 篇正文 · 首条《{head}》"
