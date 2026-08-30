#!/usr/bin/env python3
"""
gzh-batch-download.py — 公众号批量下载脚本

输入：urls.txt（一行一个 mp.weixin.qq.com/s/xxx 链接）
输出：
  - {YYYY-MM-DD}-{slug}.md          (带 frontmatter 的完整文章)
  - images/{YYYY-MM-DD}-{slug}/img_*.{jpg|png}  (本地化图片)
  - _index.md 自动覆盖 (统计 + 缺失清单)
  - _failures.txt 失败清单（如有）

依赖：Python 3.9+ 标准库（urllib, re, html.parser, pathlib, json, os）
不依赖 pip 安装，避免污染环境。

用法：
  python3 download.py                                    # 默认读 urls.txt
  python3 download.py urls-bilibili.txt "B站up主"        # 自定义 URL 列表 + 来源名
  python3 download.py --dry-run                          # 只解析不入库
  python3 download.py --resume                           # 跳过已成功下载的

设计参考：link-to-inbox skill 公众号章节逻辑（02.微信文章/images/{日期-作者-标题}）
"""
import sys
import re
import json
import os
import time
import urllib.request
import urllib.error
import urllib.parse
import argparse
import hashlib
from pathlib import Path
from html.parser import HTMLParser
from datetime import datetime

# ============ 配置 ============
SCRIPT_DIR = Path(__file__).parent.resolve()
VAULT_02_WECHAT = SCRIPT_DIR.parent  # 02.微信文章/
ARCHIVE_DIR = SCRIPT_DIR
IMAGES_DIR = ARCHIVE_DIR / "images"

USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
REFERER = "https://mp.weixin.qq.com/"
REQUEST_DELAY = 2.5  # 秒，避免触发微信限流
MAX_RETRIES = 3
TIMEOUT = 30


# ============ HTML 解析 ============
class WechatArticleParser(HTMLParser):
    """从微信公众号文章 HTML 提取：标题、作者、发布时间、正文、图片。

    标题提取优先级（实测 2026-08-30）：
      1. <meta property="og:title" content="...">      ← 最稳
      2. <element class="js_title_inner">...</element>  ← 标题容器
      3. <h1 id="rich_media_title">...</h1>              ← 老版本
    """

    def __init__(self):
        super().__init__()
        self.in_title = False
        self.in_content = False
        self.in_js_title_inner = False
        self.title = ""
        self.author = ""
        self.publish_time = ""
        self.body_text_parts = []
        self.image_urls = []  # 保留顺序去重
        self.image_seen = set()
        self.current_href = None
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        # 标题：三种结构都认
        if tag == "h1" and "rich_media_title" in attrs_dict.get("id", ""):
            self.in_title = True
        if attrs_dict.get("class") and "js_title_inner" in attrs_dict.get("class", ""):
            self.in_js_title_inner = True
        if tag == "div" and attrs_dict.get("id") == "js_content":
            self.in_content = True
        if self.in_content and tag == "img":
            src = (
                attrs_dict.get("data-src")
                or attrs_dict.get("data-original-src")
                or attrs_dict.get("src")
                or ""
            )
            if "mmbiz.qpic.cn" in src and src not in self.image_seen:
                self.image_seen.add(src)
                # 把 wx_fmt 参数去掉，拿到原图
                src_clean = re.sub(r"&wx_fmt=\w+", "", src)
                self.image_urls.append(src_clean)
        if tag in ("script", "style"):
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag == "h1":
            self.in_title = False
        if tag in ("div", "span", "p") and self.in_js_title_inner:
            self.in_js_title_inner = False
        if tag == "div" and self.in_content:
            # 简化判断：js_content 闭合
            self.in_content = False
        if tag in ("script", "style"):
            self._skip_depth = max(0, self._skip_depth - 1)

    def handle_data(self, data):
        if self._skip_depth > 0:
            return
        if self.in_title or self.in_js_title_inner:
            self.title += data
        elif self.in_content:
            text = data.strip()
            if text:
                self.body_text_parts.append(text)


def fetch_html(url):
    """抓 HTML，失败重试。"""
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Referer": REFERER,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                raw = resp.read()
                # 微信返回的可能不是 utf-8，HTML 里通常有 charset 声明
                charset_match = re.search(
                    rb'<meta[^>]+charset=["\']?([^"\'>]+)', raw[:2000], re.IGNORECASE
                )
                charset = charset_match.group(1).decode("ascii", "ignore").lower() if charset_match else "utf-8"
                if charset not in ("utf-8", "utf8", "gbk", "gb2312"):
                    charset = "utf-8"
                try:
                    return raw.decode(charset, errors="replace")
                except LookupError:
                    return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, RuntimeError) as e:
            last_err = e
            if attempt < MAX_RETRIES:
                time.sleep(REQUEST_DELAY * attempt)
    raise RuntimeError(f"抓取失败：{url} → {last_err}")


def extract_publish_time(html):
    """从 HTML 提取发布时间：优先 meta 标签，其次 js 里。"""
    # 1. publish_time meta
    m = re.search(
        r'<meta[^>]+name=["\']publish_time["\'][^>]+content=["\']([^"\']+)',
        html,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()
    # 2. var publish_time
    m = re.search(r'var\s+publish_time\s*=\s*["\']([^"\']+)', html)
    if m:
        return m.group(1).strip()
    # 3. 全文搜 yyyy-mm-dd hh:mm
    m = re.search(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})", html)
    if m:
        return m.group(1)
    return ""


def extract_appmsg_token(html):
    """提取 appmsg_token（用于在下载图片时构造 Referer，不是必须）。"""
    m = re.search(r'window\.__appmsg_token\s*=\s*["\']([^"\']+)', html)
    return m.group(1) if m else ""


def parse_article(url, html):
    """解析 HTML，返回 {title, author, publish_time, body_md, image_urls}。"""
    parser = WechatArticleParser()
    try:
        parser.feed(html)
    except Exception:
        pass  # 容错：解析失败也继续

    # 标题优先级：og:title meta > js_title_inner > h1#rich_media_title
    title = ""
    m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.IGNORECASE)
    if m:
        title = m.group(1).strip()
    if not title:
        title = parser.title.strip()
    if not title:
        title = "未命名"

    body_text = "\n\n".join(parser.body_text_parts).strip()
    publish_time = extract_publish_time(html)
    image_urls = parser.image_urls

    # 作者：常见位置（按优先级）
    author = ""
    for pattern in [
        r'<meta[^>]+name=["\']author["\'][^>]+content=["\']([^"\']+)',
        r'var\s+author\s*=\s*["\']([^"\']+)',
        r'var\s+nickname\s*=\s*["\']([^"\']+)',
        r'<a[^>]+id=["\']js_name["\'][^>]*>([^<]+)</a>',
    ]:
        m = re.search(pattern, html, re.IGNORECASE)
        if m:
            author = m.group(1).strip()
            break

    return {
        "title": title,
        "author": author or "未知",
        "publish_time": publish_time,
        "body_text": body_text,
        "image_urls": image_urls,
        "url": url,
    }


# ============ 图片下载 ============
def download_image(url, dest_path):
    """下载图片，重试 + 防盗链处理。"""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Referer": REFERER,
                    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                data = resp.read()
                dest_path.write_bytes(data)
                return True
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
            if attempt < MAX_RETRIES:
                time.sleep(REQUEST_DELAY * attempt)
    return False


# ============ 文件落地 ============
def slugify(text, max_len=80):
    """标题转文件名安全 slug。"""
    # 保留中文 + 英文 + 数字，去掉特殊符号
    text = re.sub(r"[\\/:*?\"<>|]+", "", text)
    text = re.sub(r"\s+", "-", text.strip())
    if len(text) > max_len:
        text = text[:max_len]
    return text or "untitled"


def normalize_date(publish_time, html=""):
    """把 publish_time 归一为 YYYY-MM-DD，找不到就用 HTML 里最早的日期。"""
    if publish_time:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", publish_time)
        if m:
            return m.group(1)
    m = re.search(r"(\d{4}-\d{2}-\d{2})", html)
    if m:
        return m.group(1)
    return datetime.now().strftime("%Y-%m-%d")


def url_fingerprint(url):
    """从 mp.weixin.qq.com/s/xxx 链接取末 6 字符作为唯一指纹。"""
    m = re.search(r"/s/([A-Za-z0-9_-]+)", url)
    return m.group(1)[-6:] if m else ""


def article_to_markdown(parsed, slug, date_str, local_images, source_name):
    """把解析结果转成 markdown + YAML frontmatter。"""
    # 图片占位符：![]() 占位 → ![](./images/{slug}/img_01.jpg)
    img_md_lines = []
    for i, local_rel in enumerate(local_images, 1):
        img_md_lines.append(f"![图{i}]({local_rel})")
    img_block = "\n\n".join(img_md_lines)

    body = parsed["body_text"]
    # 简单处理：在 body 末尾追加图片块（更精细的实现需匹配段落，但很多公众号正文是文字在前图片在后）
    body_md = body + "\n\n" + img_block if img_block else body

    frontmatter = {
        "title": parsed["title"],
        "created": date_str,
        "source": f"微信公众号 - {source_name}",
        "source_url": parsed["url"],
        "date": date_str,
        "imported_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "author": parsed["author"],
        "tags": [
            "公众号历史稿",
            source_name,
            "待提炼",
            "#type/归档",
        ],
        "type": "inbox-raw",
        "extraction_status": "WebFetch + curl + urllib; mmbiz.qpic.cn 图片本地化",
        "images_path": f"./images/{slug}/",
    }
    yaml_lines = ["---"]
    for k, v in frontmatter.items():
        if isinstance(v, list):
            yaml_lines.append(f"{k}:")
            for item in v:
                yaml_lines.append(f"  - {item}")
        else:
            # YAML 转义
            v_escaped = str(v).replace('"', '\\"')
            yaml_lines.append(f'{k}: "{v_escaped}"')
    yaml_lines.append("---\n")
    fm = "\n".join(yaml_lines)

    quote = (
        f"> **来源**：微信公众号 · {source_name} · {parsed['author']} · {date_str}\n"
        f"> **原链接**：{parsed['url']}\n"
    )
    return f"{fm}\n# {parsed['title']}\n\n{quote}\n{body_md}\n"


# ============ 主流程 ============
def process_one(url, source_name, dry_run=False, resume=False):
    """处理单篇文章，返回 dict 状态。"""
    status = {
        "url": url,
        "title": "",
        "slug": "",
        "date": "",
        "image_count": 0,
        "image_failed": 0,
        "error": None,
    }
    try:
        html = fetch_html(url)
        parsed = parse_article(url, html)
        date_str = normalize_date(parsed["publish_time"], html)
        base_slug = f"{date_str}-{slugify(parsed['title'])}"
        # 防 slug 冲突：URL 指纹作为后缀（仅当目标 .md 已存在时启用）
        candidate_slug = base_slug
        md_path = ARCHIVE_DIR / f"{candidate_slug}.md"
        if md_path.exists() and not dry_run:
            # 已存在 → 加 URL 指纹后缀避免覆盖
            fp = url_fingerprint(url)
            candidate_slug = f"{base_slug}-{fp}" if fp else f"{base_slug}-{int(time.time())}"
            md_path = ARCHIVE_DIR / f"{candidate_slug}.md"
        slug = candidate_slug
        status["title"] = parsed["title"]
        status["slug"] = slug
        status["date"] = date_str

        if dry_run:
            status["info"] = (
                f"dry-run 解析成功：title='{parsed['title'][:40]}' "
                f"author='{parsed['author']}' "
                f"date='{date_str}' "
                f"images={len(parsed['image_urls'])} "
                f"body_chars={len(parsed['body_text'])}"
            )
            return status

        if resume and md_path.exists():
            status["info"] = "已存在，跳过"
            return status

        # 下载图片
        img_dir = IMAGES_DIR / slug
        img_dir.mkdir(parents=True, exist_ok=True)
        local_images = []
        image_failed = 0
        for i, img_url in enumerate(parsed["image_urls"], 1):
            # 推断扩展名
            ext_match = re.search(r"\.(jpg|jpeg|png|gif|webp)(?:\?|$)", img_url, re.IGNORECASE)
            ext = ext_match.group(1).lower() if ext_match else "jpg"
            if ext == "jpeg":
                ext = "jpg"
            local_name = f"img_{i:02d}.{ext}"
            local_path = img_dir / local_name
            ok = download_image(img_url, local_path)
            if ok:
                local_images.append(f"./images/{slug}/{local_name}")
                status["image_count"] += 1
            else:
                image_failed += 1
                status["image_failed"] += 1
        status["image_failed"] = image_failed

        # 写 markdown
        md_content = article_to_markdown(parsed, slug, date_str, local_images, source_name)
        md_path.write_text(md_content, encoding="utf-8")
        status["info"] = "ok"
        return status

    except Exception as e:
        status["error"] = str(e)
        return status


def generate_index(results, source_name):
    """自动覆盖 _index.md：统计 + 缺失清单。"""
    ok = [r for r in results if r.get("info") == "ok"]
    failed = [r for r in results if r.get("error")]
    skipped = [r for r in results if r.get("info") == "已存在，跳过"]
    total_images = sum(r.get("image_count", 0) for r in results)
    failed_images = sum(r.get("image_failed", 0) for r in results)

    lines = [
        "---",
        'title: "历史归档 · ' + source_name + '"',
        "created: " + datetime.now().strftime("%Y-%m-%d"),
        f"updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"source: 微信公众号 - {source_name}（原号）",
        "type: archive-index",
        "status: 归档完成",
        "tags:",
        "  - 公众号历史稿",
        f"  - {source_name}",
        "  - 归档索引",
        "---",
        "",
        f"# 历史归档 · {source_name}",
        "",
        "> 原公众号 **" + source_name + "** 已申请注销，本目录为全部已发布文章的本地归档副本。",
        "",
        "## 归档统计",
        "",
        f"- 处理总数：**{len(results)}**",
        f"- 成功下载：**{len(ok)}**",
        f"- 已存在跳过：**{len(skipped)}**",
        f"- 失败：**{len(failed)}**",
        f"- 图片下载：**{total_images}** 张成功，**{failed_images}** 张失败",
        f"- 归档时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]

    if failed:
        lines.append("## 失败清单（需手动补救）")
        lines.append("")
        for r in failed:
            lines.append(f"- ❌ {r['url']} — {r['error']}")
        lines.append("")

    if any(r.get("image_failed", 0) for r in results):
        lines.append("## 图片缺失清单")
        lines.append("")
        for r in results:
            if r.get("image_failed", 0):
                lines.append(f"- ⚠️ {r.get('slug', r['url'])} 缺 {r['image_failed']} 张图")
        lines.append("")

    lines.append("## 成功列表")
    lines.append("")
    lines.append("| 日期 | 标题 | 图片 |")
    lines.append("|---|---|---|")
    for r in ok + skipped:
        lines.append(
            f"| {r.get('date', '?')} | [{r.get('title', '?')}]({r.get('slug', '')}.md) | {r.get('image_count', 0)} |"
        )
    lines.append("")

    index_path = ARCHIVE_DIR / "_index.md"
    index_path.write_text("\n".join(lines), encoding="utf-8")
    return index_path


def main():
    parser = argparse.ArgumentParser(description="公众号批量下载（基于 Python 标准库）")
    parser.add_argument("urls_file", nargs="?", default="urls.txt", help="URL 列表文件（一行一个 mp.weixin.qq.com/s/xxx）")
    parser.add_argument("source_name", nargs="?", default="希式AI实战笔记", help="公众号名（用于归档 frontmatter 和目录命名）")
    parser.add_argument("--dry-run", action="store_true", help="只解析不入库")
    parser.add_argument("--resume", action="store_true", help="跳过已存在的 .md 文件")
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY, help=f"每篇间隔秒数（默认 {REQUEST_DELAY}）")
    args = parser.parse_args()

    urls_file = ARCHIVE_DIR / args.urls_file
    if not urls_file.exists():
        print(f"❌ URL 列表不存在：{urls_file}")
        print(f"   请创建该文件，一行一个 mp.weixin.qq.com/s/xxx")
        sys.exit(1)

    urls = [
        line.strip()
        for line in urls_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not urls:
        print(f"❌ {urls_file} 是空的")
        sys.exit(1)

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    print(f"📥 开始批量下载：{args.source_name}")
    print(f"   URL 数：{len(urls)}")
    print(f"   目标目录：{ARCHIVE_DIR}")
    if args.dry_run:
        print("   ⚠️  DRY-RUN 模式：只解析不入库")
    if args.resume:
        print("   ⚠️  RESUME 模式：跳过已存在的文件")
    print()

    results = []
    for i, url in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {url}")
        status = process_one(url, args.source_name, dry_run=args.dry_run, resume=args.resume)
        results.append(status)
        if status.get("error"):
            print(f"    ❌ {status['error']}")
        elif status.get("info") == "ok":
            img_info = f"+ {status['image_count']} 图" if status['image_count'] else "无图"
            print(f"    ✓ {status['title'][:30]}  {img_info}")
        elif status.get("info") == "已存在，跳过":
            print(f"    ↩ 已存在")
        else:
            print(f"    · {status.get('info', '')}")
        if i < len(urls):
            time.sleep(args.delay)

    # 统计面板
    print()
    print("=" * 60)
    print(f"✓✓✓ 批量归档完成")
    print(f"   成功：{sum(1 for r in results if r.get('info') == 'ok')}")
    print(f"   跳过：{sum(1 for r in results if r.get('info') == '已存在，跳过')}")
    print(f"   失败：{sum(1 for r in results if r.get('error'))}")
    print(f"   图片：{sum(r.get('image_count', 0) for r in results)} 张成功")
    print("=" * 60)

    # 生成索引
    if not args.dry_run:
        generate_index(results, args.source_name)
        print(f"\n📊 索引已更新：{ARCHIVE_DIR / '_index.md'}")
        # 失败清单
        failures = [r for r in results if r.get("error")]
        if failures:
            fail_path = ARCHIVE_DIR / "_failures.txt"
            fail_path.write_text(
                "\n".join(f"{r['url']}\t{r['error']}" for r in failures),
                encoding="utf-8",
            )
            print(f"⚠️  失败清单已写入：{fail_path}")


if __name__ == "__main__":
    main()