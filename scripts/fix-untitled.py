#!/usr/bin/env python3
"""
fix-untitled.py — 修补被微信回收的"未命名"文章

微信会保留 URL 占位但删除实际内容，导致 download.py 抓不到 title。
本脚本把这种文章的 title 改成"内容已被微信回收 (<URL指纹>)"，保留 source_url 便于追踪。

用法：
  python3 fix-untitled.py [目录]    # 默认当前目录
"""
import sys
import re
import glob
from pathlib import Path

target_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
print(f"🔍 扫描目录：{target_dir}")

fixed = 0
for f in sorted(target_dir.glob("*.md")):
    if f.name in ("README.md", "_index.md"):
        continue
    content = f.read_text(encoding="utf-8")
    if 'title: "未命名"' not in content:
        continue

    m = re.search(r'source_url:\s*"([^"]+)"', content)
    if not m:
        continue
    url = m.group(1)
    fp_match = re.search(r"/s/([A-Za-z0-9_-]+)", url)
    fp = fp_match.group(1)[-8:] if fp_match else "unknown"

    new_title = f"内容已被微信回收 ({fp})"
    new_content = content.replace('title: "未命名"', f'title: "{new_title}"')
    new_content = new_content.replace("# 未命名", f"# {new_title}")
    new_content = new_content.replace(
        "> **来源**：微信公众号",
        "> **⚠️ 此文章已被微信后台删除内容，仅 URL 占位**\n> **来源**：微信公众号",
    )
    new_content = new_content.replace(
        'type: "inbox-raw"',
        'type: "inbox-raw"\nstatus: "微信已删除，仅 URL 占位"',
    )

    f.write_text(new_content, encoding="utf-8")
    print(f"  ✓ {f.name}: {new_title}")
    fixed += 1

print(f"\n✅ 共修复 {fixed} 个未命名文章")
