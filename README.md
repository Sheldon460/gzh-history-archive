# 公众号历史归档工具 (gzh-history-archive)

> 批量导出你的微信公众号全部历史文章到本地 Markdown + 图片本地化，适用于**注销前的备份**、**跨平台内容迁移**、**个人语料库建设**。

零 pip 依赖 · 实测 135 篇文章 14 分钟归档完成 · 100% URL 覆盖率

## 特性

- ✅ **全量下载**：通过 mp.weixin.qq.com 后台 API 一次性拿到全部历史 URL（不依赖任何第三方工具）
- ✅ **图片本地化**：自动下载 mmbiz.qpic.cn 图片到 `images/{slug}/`，避免防盗链
- ✅ **零依赖**：纯 Python 3.9+ 标准库（urllib + html.parser），不污染 pip 环境
- ✅ **3 层 title fallback**：og:title meta → js_title_inner → h1#rich_media_title
- ✅ **slug 冲突保护**：URL 指纹作为后缀，避免同日期同标题文章被覆盖
- ✅ **幂等**：`--resume` 跳过已下载，支持中断恢复
- ✅ **微信已删除内容识别**：自动标记为 `内容已被微信回收 (<指纹>)`，保留 source_url
- ✅ **自动生成索引**：`_index.md` 含统计 + 成功列表 + 失败清单
- ✅ **完整 frontmatter**：title/date/source/author/tags 全部规范

## 已实测案例

| 日期 | 公众号 | 文章 | 图片 | 耗时 | 备注 |
|---|---|---|---|---|---|
| 2026-08-30 | 希式 AI 实战笔记 | 135（131 完整 + 4 微信已回收） | 197 | 14 分钟 | 100% URL 覆盖 |

## 安装

```bash
# 1. 安装 browser-act（WorkBuddy skill 系统）
#    通常已预装，可跳过

# 2. 克隆本仓库
git clone https://github.com/Sheldon460/gzh-history-archive.git
cd gzh-history-archive

# 3. 验证 Python 环境
python3 --version   # 需要 3.9+
```

## 使用

### 4 阶段流程

#### Phase 1：拿 URL（5 分钟）

参见 [`scripts/extract-urls.md`](scripts/extract-urls.md)。核心：用 `browser-act` 进 mp.weixin.qq.com 后台 → 浏览器内 `fetch()` 调 `/cgi-bin/appmsgpublish` API → 写到 `urls.txt`。

#### Phase 2：dry-run 验证（30 秒）

```bash
head -10 urls.txt | grep -v '^#' | grep -v '^$' > /tmp/test.txt
python3 scripts/gzh-download.py /tmp/test.txt "<公众号名>" --dry-run
```

预期看到真实 title/author/date/images，不是"未命名"。

#### Phase 3：全量下载（5-15 分钟）

```bash
python3 scripts/gzh-download.py
# 或自定义参数
python3 scripts/gzh-download.py urls.txt "公众号名" --delay 5
```

#### Phase 4：重试 + 修补（1-5 分钟）

```bash
# 重试失败的文章
python3 scripts/gzh-download.py _failures.txt "<公众号名>" --delay 5

# 修补 slug 冲突的 missing URL
python3 scripts/gzh-download.py /tmp/missing-urls.txt "<公众号名>" --delay 2
```

## 输出结构

```
<工作目录>/
  ├─ README.md            # 本次归档记录
  ├─ _index.md            # 自动生成：统计 + 失败清单 + 成功列表
  ├─ urls.txt             # 源 URL 列表（带注释头）
  ├─ _failures.txt        # 失败 URL（如有）
  ├─ <日期>-<标题>.md     # N 篇正文（带 YAML frontmatter）
  └─ images/
      └─ <日期>-<标题>/   # 每篇文章配图
          ├─ img_01.jpg
          └─ img_02.png
```

## 工具链

| 工具 | 用途 | 必须 |
|---|---|---|
| `browser-act` (chrome-direct) | 复用 Chrome 登录态进 mp.weixin.qq.com | ✅ |
| `python3` (3.9+) | 跑下载脚本 | ✅ |
| `curl` (debug 用) | 手动验证 API | ❌ |
| `gh` (GitHub CLI) | 上传代码到 GitHub | ❌ |

## 适用与不适用

### ✅ 适用
- 你自己是公众号管理员（chrome-direct 复用登录态）
- 注销公众号前的最后一次完整备份
- 把内容搬到 Notion / Obsidian / Hugo / 个人博客
- 个人语料库建设（500+ 篇文章统一检索）

### ❌ 不适用
- **别人的公众号**（你不是管理员）—— 只能通过搜狗拿最近 10 篇，且无合法授权
- **海外内容**（微信公众号 = 中国大陆，移动端限制）
- **实时同步**（这是离线一次性导出，不支持增量）

## 已知限制

| 限制 | 说明 | 应对 |
|---|---|---|
| 微信已删除内容 | URL 占位但 HTML 里 og:title/js_content 全空 | 自动标记为 `内容已被微信回收 (<指纹>)` |
| mmbiz.qpic.cn 防盗链 | 不带 Referer 会 403 | 脚本自动带 `Referer: https://mp.weixin.qq.com/` |
| IncompleteRead（网络中断） | 大文件传输偶发中断 | `--delay 5` + `--resume` 重试 |
| slug 冲突 | 同日期同标题文章占 9/135 | URL 指纹后缀（base_slug-{6字符}） |
| 文章无图片 | 部分文章纯文字 | images/ 子目录可能为空 |

## 常见问题

**Q: token 怎么拿？**
A: 浏览器登录 mp.weixin.qq.com 后，URL 里 `home?t=home/index&token=<数字>`。token 过期重新登录后会变。

**Q: 必须用 chrome-direct 吗？**
A: 不是必须，但 chrome-direct 复用 Chrome 登录态无需额外 cookie。也可以手动复制 Chrome cookie 后用 curl 调用 API。

**Q: download.py 失败怎么办？**
A: 看 `_failures.txt` 列了失败 URL；重试用 `--delay 5`；网络问题用 `--resume` 跳过已成功的。

**Q: 怎么整合到 Obsidian vault？**
A: 把整个工作目录复制到 `<vault>/02.微信文章/历史归档-<号名>-<日期>/` 即可。frontmatter 模板已对齐 vault 规范。

**Q: 阅读量、点赞、评论数据怎么抓？**
A: download.py 不抓元数据。需要元数据请用 [`luyufanzhi/wechat-article-exporter`](https://github.com/luyufanzhi/wechat-article-exporter) 在线版（需登录态）。本工具专注正文 + 图片备份。

## 贡献

欢迎提 Issue / PR。**特别欢迎**：
- 适配其他平台（头条号、知乎专栏、简书）
- 增量同步支持
- frontmatter 模板自定义

## License

MIT

## 相关项目

- [`link-to-inbox`](https://github.com/...) — 通用跨平台链接归档到 Obsidian
- [`luyufanzhi/wechat-article-exporter`](https://github.com/luyufanzhi/wechat-article-exporter) — 含元数据的批量下载（需要 Chrome 扫码）
- [`jackwener/wechat-article-to-markdown`](https://github.com/jackwener/wechat-article-to-markdown) — Camoufox 反爬单篇下载

## 作者

Sheldon460 · 自媒体博主 → AI 提效私教
