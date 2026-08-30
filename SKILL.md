---
name: gzh-history-archive
description: 微信公众号历史归档工具。批量导出公众号全部历史文章到本地 Markdown + 图片本地化，适用于公众号注销前的备份、跨平台内容迁移、个人语料库建设。两步流程：(1) 用 browser-act chrome-direct 进 mp.weixin.qq.com 后台，从「发表记录」API（/cgi-bin/appmsgpublish?type=101_1_102_103）一次性拿全全部 URL；(2) 用 Python 标准库脚本（urllib + html.parser）批量抓正文 + 图片到本地。零 pip 依赖。已实测 2026-08-30 一次成功归档 135 篇文章 + 197 张图片 + 4 篇被微信回收文章的占位标记。
agent_created: true
---

# 公众号历史归档 Skill

## 何时使用

- **注销公众号前的备份**：必须在 7 天冻结期内完成，否则不可逆丢失
- **跨平台内容迁移**：把公众号内容搬到 Notion、Obsidian、Hugo、个人博客
- **个人语料库建设**：把 100+ 篇文章统一索引为可检索的本地 Markdown
- **学术 / 合规需求**：保留自己创作内容的可验证时间戳证据

## 何时**不要**使用

- ❌ 别人的公众号（不是管理员）—— 只能拿到最近 10 篇（搜狗限制），且无合法授权
- ❌ 海外内容（微信公众号 = 中国大陆，移动端访问限制）
- ❌ 需要实时同步（这是离线一次性导出工具，不支持增量）

## 环境要求

### 系统
- **macOS / Linux**（Windows 未实测，Python 标准库跨平台应可跑）
- **Python 3.9+**（macOS 自带 3.9+；用 `python3 --version` 验证）

### 工具链
| 工具 | 用途 | 来源 |
|---|---|---|
| **browser-act** | 进 mp.weixin.qq.com 后台 + 调用 API | WorkBuddy skill（user-level） |
| **chrome-direct 浏览器** | 直接控制用户 Chrome，**复用已有登录态**（无需扫码） | `browser-act browser list` 中找 `direct_local_<数字>` |
| **Python urllib + html.parser** | 抓取单篇文章 + 解析 HTML | 标准库 |
| **Git** | 上传代码到 GitHub（可选） | 系统自带 |

### 验证环境

```bash
python3 --version            # 3.9+
which browser-act            # /Users/sheldon/.local/bin/browser-act
browser-act browser list     # 至少有一个 chrome-direct 浏览器
gh auth status               # 如果要推 GitHub
```

## 工具链详解

### 1. browser-act chrome-direct（关键）

**为什么必须 chrome-direct**：

mp.weixin.qq.com 公众号后台**只能识别 cookie 登录**。curl 调用 API 必须带正确 cookie，否则返回 `{"base_resp":{"ret":200003,"err_msg":"invalid session"}}`。

chrome-direct 直接复用用户 Chrome 的登录态，无需扫码也无需手动复制 cookie。这是获取 100% URL 列表的唯一稳定路径。

**获取浏览器 ID**：
```bash
browser-act browser list
# 输出示例：
#   id=direct_local_109107646876876948 type=chrome-direct
#   id=chrome_local_xxx            type=chrome    ← 不要用这种（独立 Chrome）
```

### 2. mp.weixin.qq.com 发表记录 API

**端点**：
```
GET https://mp.weixin.qq.com/cgi-bin/appmsgpublish?
    sub=list&
    begin=0&           # 分页起点（每次 +20）
    count=20&          # 单页上限 20
    type=101_1_102_103& # 发表类型（全部：群发 + 发布 + 原创声明）
    free_publish_type=1_102_103&
    sub_action=list_ex&
    search_card=0&
    fingerprint=<hash>&  # 浏览器自动带，无需手动构造
    token=<your_token>&   # 从浏览器 URL 拿
    lang=zh_CN&
    f=json&
    ajax=1
```

**关键限制**：
- `count` 上限 **20**（即便传 200 也只返回 20）
- 必须分页：`begin=0, 20, 40, 60, ..., total_count`
- `f=json&ajax=1` 必须加，否则返回 HTML
- `token` 从登录后的 URL 拿（如 `home?t=home/index&token=1498496058`）

**响应结构**（`publish_page` 字段是 JSON 字符串，需要二次 parse）：
```json
{
  "base_resp": {"ret": 0, "err_msg": "ok"},
  "is_admin": true,
  "publish_page": "{\"total_count\":157,\"publish_count\":69,\"masssend_count\":88,\"publish_list\":[...]}"
}
```

每篇文章元数据：
```json
{
  "publish_type": 101,
  "publish_info": "{\"appmsgex\":[{\"link\":\"https://mp.weixin.qq.com/s/xxx\",\"title\":\"...\",\"update_time\":1786253092,\"copyright_type\":1,\"is_deleted\":false,...}]}"
}
```

- `copyright_type === 1` → **原创**
- `is_deleted === true` → 跳过（不写到 urls.txt）
- `link` → 直接就是 `mp.weixin.qq.com/s/<base64>` URL

### 3. download.py（已实现的批量下载脚本）

零 pip 依赖，纯 Python 标准库。功能：
- 解析单篇 HTML（3 层 title fallback）
- 下载 mmbiz.qpic.cn 图片到 `images/{slug}/`
- 生成带 YAML frontmatter 的 Markdown
- 内置重试 + 2.5s 间隔 + 防盗链 Referer
- 幂等（`--resume` 跳过已下载）
- slug 冲突保护（URL 指纹后缀）
- 自动生成 `_index.md`（统计 + 失败清单）
- `--dry-run` 只解析不入库

## 使用步骤（4 阶段）

### Phase 1：拿到全部 URL（5 分钟）

```bash
# 1. 创建工作目录
mkdir -p ~/Downloads/gzh-export/<公众号名>
cd ~/Downloads/gzh-export/<公众号名>

# 2. 启动 browser session（替换 YOUR_BROWSER_ID）
browser-act --session gzh-export browser open YOUR_BROWSER_ID https://mp.weixin.qq.com/

# 3. 等待加载
browser-act --session gzh-export wait stable --timeout 15000

# 4. 在浏览器里 fetch API（一次性拿全部 URL，含分页）
browser-act --session gzh-export eval "
(async function(){
  const all = [];
  for(let begin=0; begin<200; begin+=20){
    const url = 'https://mp.weixin.qq.com/cgi-bin/appmsgpublish?sub=list&begin='+begin+'&count=20&query=&type=101_1_102_103&free_publish_type=1_102_103&sub_action=list_ex&token=YOUR_TOKEN&lang=zh_CN&f=json&ajax=1';
    const resp = await fetch(url, {credentials:'include', headers:{'X-Requested-With':'XMLHttpRequest'}});
    const data = await resp.json();
    if(!data.publish_page)continue;
    const page = JSON.parse(data.publish_page);
    all.push(...page.publish_list);
    if(all.length >= page.total_count)break;
  }
  return JSON.stringify({total:all.length, is_admin:window.__admin});
})()
"

# 5. 提取 URL 写到 urls.txt（见 scripts/extract-urls.md）
```

> ⚠️ **token** 在浏览器登录后的 URL 里（如 `home?t=home/index&token=1498496058`）。
> token **不是 cookie**，是会话标识，会过期；过期重新登录后会变。

### Phase 2：dry-run 验证解析能力（30 秒）

```bash
# 取 urls.txt 前 3 个 URL 测试
head -10 urls.txt | grep -v '^#' | grep -v '^$' > /tmp/test.txt

python3 scripts/gzh-download.py /tmp/test.txt "<公众号名>" --dry-run
```

预期输出（每篇）：
```
[1/3] https://mp.weixin.qq.com/s/xxx
    · dry-run 解析成功：title='真实标题' author='作者' date='YYYY-MM-DD' images=N body_chars=N
```

**重点检查项**：
- `title` 不是"未命名"（说明 og:title meta 提取成功）
- `images` ≥ 0（有图的文章应该 > 0）
- `date` 是 YYYY-MM-DD 格式

### Phase 3：全量下载（5-15 分钟）

```bash
python3 scripts/gzh-download.py --delay 2
```

输出：
```
✓✓✓ 批量归档完成
   成功：133
   跳过：0
   失败：2
   图片：189 张成功
```

### Phase 4：重试失败 + 修补（1-5 分钟）

```bash
# 1. 看失败清单
cat _failures.txt

# 2. 重试（--delay 5 更保守）
python3 scripts/gzh-download.py _failures.txt "<公众号名>" --delay 5

# 3. 修补 slug 冲突（同日期同标题文章）
python3 scripts/gzh-download.py /tmp/missing-urls.txt "<公众号名>" --delay 2
```

## 输出目录结构

```
~/Downloads/gzh-export/<公众号名>/
  ├─ README.md            # 本次归档记录
  ├─ _index.md            # 自动生成：统计 + 失败清单 + 成功列表
  ├─ urls.txt             # 源 URL 列表
  ├─ _failures.txt        # 失败 URL（如有）
  ├─ <日期>-<标题>.md     # N 篇正文（带 frontmatter）
  └─ images/
      └─ <日期>-<标题>/   # 每篇文章配图
          ├─ img_01.jpg
          ├─ img_02.png
          └─ ...
```

## 已知限制与应对

| 限制 | 应对 |
|---|---|
| **微信历史接口关闭**（如 down.mptext.top 类工具） | 不依赖任何第三方工具，直接调 mp.weixin.qq.com 后台 API |
| **微信已删除内容**（URL 占位但实际无内容） | 自动标记为 `内容已被微信回收 (<指纹>)`，保留 source_url 便于追踪 |
| **mmbiz.qpic.cn 防盗链** | download.py 自动带 `Referer: https://mp.weixin.qq.com/` |
| **IncompleteRead（网络中断）** | `--delay 5` 重试 + `--resume` 跳过已成功 |
| **slug 冲突**（同日同标题） | URL 指纹后缀（`base_slug-{6字符}`） |
| **新号 cookie 状态** | chrome-direct 复用 Chrome 登录态，无需额外 cookie |

## 测试案例

| 案例 | 公众号 | 文章数 | 时间 | 结果 |
|---|---|---|---|---|
| 2026-08-30 | 希式 AI 实战笔记 | 135 篇 + 197 图 | 14 分钟 | ✅ 100% URL 覆盖 + 131 完整 + 4 微信已回收标记 |

## 后续操作（归档完成后）

1. **走 04.提炼中枢**：金句 → `01.金句库/`、选题 → `07.选题决策/`、爆点 → `03.爆点库/`
2. **跨平台发布**：参考 `link-to-inbox` skill 的 vault 归档约定
3. **Obsidian vault 整合**：复制到 `02.微信文章/历史归档-<号名>-<日期>/`

## 详细参考

- `scripts/gzh-download.py` — 主下载脚本（含 CLI help）
- `scripts/extract-urls.md` — browser-act 提取 URL 的详细步骤
- `examples/urls.txt` — URL 列表模板
- [GitHub 仓库](https://github.com/Sheldon460/gzh-history-archive) — 项目主页
