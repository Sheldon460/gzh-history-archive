# 用 browser-act 从 mp.weixin.qq.com 后台提取全部 URL

## 为什么必须用 browser-act

mp.weixin.qq.com 公众号后台**只能识别 cookie 登录**。curl 调用 API 必须带正确 cookie，否则返回：
```json
{"base_resp":{"ret":200003,"err_msg":"invalid session"}}
```

`browser-act chrome-direct` 直接复用用户 Chrome 的登录态，无需扫码也无需手动复制 cookie。这是获取 100% URL 列表的唯一稳定路径。

## 完整步骤（实测 5 分钟）

### Step 1：确认 chrome-direct 浏览器

```bash
browser-act browser list
```

找到 `type=chrome-direct` 的浏览器，记下 `id`（如 `direct_local_109107646876876948`）。

### Step 2：打开公众号后台首页

```bash
# YOUR_BROWSER_ID 替换成 Step 1 拿到的 id
browser-act --session gzh-export browser open YOUR_BROWSER_ID https://mp.weixin.qq.com/
```

返回示例：
```
session_name=gzh-export
browser_type=chrome-direct
url=https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token=1498496058
```

**提取 `token` 值**（URL 里 `token=` 后面的数字，本例是 `1498496058`）。

### Step 3：等待页面稳定 + 验证登录

```bash
browser-act --session gzh-export wait stable --timeout 15000
browser-act --session gzh-export screenshot /tmp/mp-home.png
```

打开 `/tmp/mp-home.png` 应该看到后台首页（显示你的公众号名 + 文章列表）。

### Step 4：浏览器内 fetch API（一次性拿全）

**关键**：分页 `begin=0, 20, 40, ..., total_count`，每页最多 20 篇。

```bash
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
  window.__all = all;
  return JSON.stringify({total:all.length, total_count:all[0] ? JSON.parse(all[0].publish_info).appmsgex[0].title : 'none'});
})()
"
```

预期返回：`{"total":157,"total_count":"第一次参加..."}` 之类。

### Step 5：提取 URL + 写到 urls.txt

```bash
# 从 window.__all 提取所有 URL
browser-act --session gzh-export eval "(function(){
  return JSON.stringify(window.__all.map(item => {
    const info = JSON.parse(item.publish_info);
    return info.appmsgex[0].link;
  }).filter(u => u && u.includes('/s/')));
})()" > /tmp/all-urls.json

# 写到 urls.txt
python3 -c "
import json
urls = json.load(open('/tmp/all-urls.json'))
print(f'Got {len(urls)} URLs')
content = '# urls.txt — 从 mp.weixin.qq.com 后台 API 批量提取\n# 共 N 个 URL\n# 提取时间：<日期>\n\n' + '\n'.join(urls) + '\n'
open('urls.txt', 'w').write(content)
print('Written to urls.txt')
"
```

### Step 6：关闭会话

```bash
browser-act session close gzh-export
```

## 故障排查

| 错误 | 原因 | 解决 |
|---|---|---|
| `invalid session` | cookie 失效 | 重新登录 mp.weixin.qq.com 后再跑 |
| `total_count: 0` | token 错误或 URL 参数错 | 检查 token 是否从当前浏览器 URL 拿的 |
| `publish_page` undefined | type 参数不对 | 用 `type=101_1_102_103`（覆盖全部发表类型） |
| `is_admin: false` | 你不是管理员 | 找公众号主管理员操作 |
| fetch 抛 TypeError | Chrome 旧版不支持 `credentials:include` | 升级 Chrome |

## 备选：手动复制 cookie + curl

如果 chrome-direct 不可用，可以：

```bash
# 1. Chrome F12 → Application → Cookies → 找 mp.weixin.qq.com
# 2. 复制 __biz、uin、key、ticket 等几个关键 cookie 值
# 3. curl 调用
curl -sL "https://mp.weixin.qq.com/cgi-bin/appmsgpublish?sub=list&begin=0&count=20&type=101_1_102_103&token=YOUR_TOKEN&f=json&ajax=1" \
  -H "Cookie: __biz=...; uin=...; key=...; ticket=..." \
  -H "X-Requested-With: XMLHttpRequest" \
  -H "Referer: https://mp.weixin.qq.com/"
```

但**不推荐**——cookie 复制容易出错，且 cookie 经常会过期。

## 已实测参数

| 公众号 | token 示例 | 总数 | 原创 | 已删除 |
|---|---|---|---|---|
| 希式 AI 实战笔记 | 1498496058 | 157 | 63 | 22 |

每个 token 都跟用户绑定，**不要写死到代码里**。每次操作从浏览器 URL 实时拿。
