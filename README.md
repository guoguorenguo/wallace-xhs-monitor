# 华莱士总部小红书更新 → 钉钉群推送

完全免费、电脑关机也能跑的方案。基于 GitHub Actions（公开仓库不限时长）+ Playwright + 钉钉群机器人，每 30 分钟检查一次总部小红书账号，发现新笔记自动推送到钉钉群。

## 原理

GitHub Actions 的定时任务最短 5 分钟一次，而且高峰期会延迟或漏跑。所以这里设成每 15 分钟触发一次，脚本内部判断距上次真正检查是否满 30 分钟，不满就直接跳过。这样既能得到均匀的 30 分钟间隔，又给漏跑留了补救机会——GitHub 漏掉一次触发，下一个 15 分钟还能补上。

去重记录保存在仓库的 `state.json`，每次检查后由 GitHub 机器人自动提交回仓库，所以关机、换设备都不影响。

## 部署步骤

### 1. 准备一个 GitHub 仓库

1. 注册并登录 GitHub：https://github.com
2. 点右上角 `+` → `New repository`
3. 仓库名随意，例如 `wallace-xhs-monitor`
4. **务必选择 Public（公开）**——公开仓库的 Actions 分钟数不限，私有仓库每月只有 2000 分钟，不够用
5. 勾选 `Add a README file`，点 Create repository

### 2. 上传本目录的文件

把本文件夹里的这些文件上传到仓库对应路径：

- `monitor.py` → 仓库根目录
- `requirements.txt` → 仓库根目录
- `state.json` → 仓库根目录
- `.github/workflows/monitor.yml` → 仓库的 `.github/workflows/` 目录下

用网页上传时，可以点 `Add file` → `Upload files`，把前三个传上去；`.github/workflows` 目录需要手动新建：点 `Add file` → `Create new file`，在文件名框里输入 `.github/workflows/monitor.yml`（斜杠会自动创建目录），再把本文件内容粘贴进去。

### 3. 配置三个密钥（Secrets）

在仓库页面点 `Settings` → 左侧 `Secrets and variables` → `Actions` → `New repository secret`，依次添加：

| 名称 | 值 | 必填 |
| --- | --- | --- |
| `XHS_COOKIE` | 你的小红书登录 Cookie（获取方法见下一节） | 是 |
| `XHS_USER_ID` | 要监控的账号 ID（主页网址里 `/user/profile/` 后面那串 24 位字符） | 是 |
| `XHS_PROFILE_URL` | 账号主页的完整链接，**强烈建议填**（获取方法见 4.1） | 否但推荐 |
| `DINGTALK_WEBHOOK` | 钉钉群机器人的 Webhook 完整地址（获取方法见 3.1） | 是 |
| `DINGTALK_SECRET` | 钉钉机器人的"加签"密钥，仅当机器人用的是加签方式时才填（获取方法见 3.1） | 否 |

### 3.1 获取钉钉 Webhook 地址（两种方式都要看）

钉钉机器人有两种安全设置方式，脚本两种都支持。请先看你的机器人用的是哪种：

- **自定义关键词**：只需 `DINGTALK_WEBHOOK` 一个 Secret，关键词填 `华莱士`
- **加签（签名校验）**：除了 `DINGTALK_WEBHOOK`，还要额外配 `DINGTALK_SECRET`，值是机器人的签名密钥（以 `SEC` 开头那串）。在钉钉群设置 → 智能群助手 → 点开你的机器人 → 安全设置里能看到"加签"的密钥，复制填进 `DINGTALK_SECRET`

如果日志里出现 `errcode 310000 / 签名不匹配`，就是机器人用了加签但没配 `DINGTALK_SECRET`，按上面补上即可。

如果群里已经有机器人且你有它的地址，直接复制填进 `DINGTALK_WEBHOOK` 即可（形如 `https://oapi.dingtalk.com/robot/send?access_token=xxxxxxxx`）。如果还没有，按下面新建：

1. 打开钉钉，进入你要接收推送的那个群
2. 点群聊右上角的 `...`（三个点）→ `群设置`
3. 找到 `智能群助手`（有的版本叫 `群机器人`）→ 点右边的 `+` 或 `添加机器人`
4. 选择 `自定义` 机器人（图标是个齿轮）→ 点 `添加`
5. 填一个机器人名字，例如 `华莱士更新助手`
6. 安全设置**选 `自定义关键词`**，填入 `华莱士`（脚本推送的标题里包含这三个字，才能通过校验）
7. 点 `完成`，复制弹出的 Webhook 地址
8. 回到 GitHub 的 Secret 页面，名称填 `DINGTALK_WEBHOOK`，Value 粘贴刚才复制的整段地址，点 `Add secret`

### 4. 获取小红书 Cookie

**前提：必须先用 Chrome 登录网页版** https://www.xiaohongshu.com，没登录是找不到 Cookie 的。

**方法一（最稳，推荐）：复制整条请求**

1. 登录小红书后按 `F12` 打开开发者工具，点顶部 `Network`（网络）标签
2. **保持开发者工具开着**，按 `F5` 刷新页面，这时请求列表才会出现内容
3. 在列表顶部找名字为 `www.xiaohongshu.com`、Type 列显示 `Document` 的那一条，点它
4. 右侧切到 `Headers`（标头）→ `Request Headers`，往下翻，找到 `Cookie` 一行
   - 新版 Chrome 可能显示为 `Cookie: view source`，点一下 `view source` 才会展开完整值
   - 如果看到的是 `Cookie: a1=xxx; web_session=xxx; ...`，直接复制冒号后面的整段
5. 把复制到的整段粘贴到 `XHS_COOKIE` 这个 Secret 里（只要 `a1=...; web_session=...` 这串值，不要带 `Cookie:` 这个词）

**方法二：Application 面板直接看**

1. 开发者工具点 `Application`（应用）标签 → 左侧 `Storage` → `Cookies` → `https://www.xiaohongshu.com`
2. 右边会列出所有 Cookie 名称，逐个点开复制 Value，按 `名称=值; 名称=值` 的格式拼接，例如：
   ```
   a1=19xxxxxxxxx; web_session=030037axxxxxxxxx; webId=xxxxxxxxx
   ```
3. 至少要有 `a1`、`web_session`、`webId` 这三项，缺了会抓取失败

**如果 Request Headers 里根本看不到 Cookie 行**：多半是点错了请求——图片、CSS、JS 这类静态资源请求不带 Cookie，一定要点 `Document` 或 `Fetch/XHR` 类型的请求。

**如果列表是空的**：确认是先打开 Network 再按 F5 刷新，顺序反了不会记录请求。

注意：Cookie 一般几周到几个月会过期。过期后脚本会往钉钉群推一条"抓取失败"的提醒，届时按上面步骤重新抓一次 Cookie 更新 Secret 即可。

### 4.1 获取完整主页链接（重要）

小红书现在访问用户主页经常需要 `xsec_token` 这个参数，只填账号 ID 时接口会返回空数据（日志里表现为空但 `api_calls` 有值）。强烈建议把带 token 的完整链接填进 `XHS_PROFILE_URL`：

1. 在小红书 App 里打开华莱士官方主页，点右上角分享 → 复制链接
2. 把复制到的链接粘贴到浏览器地址栏打开，地址栏里会变成完整网址，形如：
   ```
   https://www.xiaohongshu.com/user/profile/5f8a2b3c...?xsec_token=ABxxx&xsec_source=pc_share
   ```
3. 把这条完整网址填进 `XHS_PROFILE_URL` 这个 Secret

如果分享出来的是 `xhslink.cn/xxx` 短链，直接填进去也行，脚本会自动跟随跳转。

### 5. 获取账号 ID

打开你要监控的华莱士官方小红书主页，网址形如：

```
https://www.xiaohongshu.com/user/profile/5f8a2b3c000000000101abc2
```

最后那串 24 位字符就是 `XHS_USER_ID`，复制下来。

### 6. 测试

在仓库页面点 `Actions` 标签 → 左侧选 `华莱士总部小红书更新监控` → 右侧点 `Run workflow` → 再点绿色按钮 `Run workflow`。

首次运行会推送一条"监控已启动"的消息到钉钉群，并把当前已有的笔记记录下来（不会推一堆历史笔记）。之后每 30 分钟自动检查，有新笔记才会推送。

### 7. 钉钉机器人安全设置

如果钉钉群机器人设置的是"加签"安全方式，需要把签名密钥也配到脚本里；如果是"自定义关键词"，确保关键词包含"华莱士"三个字（脚本推送标题里已包含）。最简单的做法是建机器人时选"自定义关键词"并填 `华莱士`。

## 常见问题

**账号明明更新了却没推送？**
先看日志里的 `diagnostics`：
- 如果 `api_success: 0` 但 `data_keys` 里是 `notes`——这是接口字段名的版本差异，脚本已兼容 `notes` 和 `items` 两种结构，把 `monitor.py` 更新到最新版即可
- 如果 `dom_notes` 有值但标题全是"无标题"——说明走了 DOM 兜底，同样更新脚本让接口解析生效
- 如果 `api_success > 0` 且 `sample_titles` 有真实标题——说明抓取正常，此时没推送只是因为这几篇都在去重记录里，属于正常

**钉钉没收到消息？**
点 Actions 里那次运行的日志，看报错。`errcode` 相关错误基本是 Webhook 不对或关键词不匹配。

**日志显示 no notes fetched？**
Cookie 过期了，按第 4 步重新抓一次。

**定时任务停了？**
公开仓库如果连续 60 天没有任何活动，GitHub 会自动禁用定时任务。本项目每 15 分钟触发一次，属于持续活动，不会触发这个限制。如果手动改过仓库可见性，注意检查。

## 文件说明

- `monitor.py`：主脚本，负责抓取、去重、推送
- `.github/workflows/monitor.yml`：定时任务配置，每 15 分钟触发
- `state.json`：去重状态记录，由脚本自动更新
- `requirements.txt`：Python 依赖
