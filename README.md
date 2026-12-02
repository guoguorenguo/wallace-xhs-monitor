# 华莱士总部小红书更新 → 钉钉群推送

完全免费、电脑关机也能跑的方案。基于 GitHub Actions（公开仓库不限时长）+ Playwright + 钉钉群机器人，每 45 分钟检查一次总部小红书账号，发现新笔记自动推送到钉钉群。

## 原理

GitHub Actions 的定时任务最短 5 分钟一次，cron 没法直接写"每 45 分钟"。所以这里设成每 15 分钟触发一次，脚本内部判断距上次真正检查是否满 45 分钟，不满就直接跳过。这样既能做到均匀的 45 分钟，又不浪费额度。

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

| 名称 | 值 |
| --- | --- |
| `XHS_COOKIE` | 你的小红书登录 Cookie（获取方法见下一节） |
| `XHS_USER_ID` | 要监控的账号 ID（主页网址里 `/user/profile/` 后面那串 24 位字符） |
| `DINGTALK_WEBHOOK` | 钉钉群机器人的 Webhook 完整地址 |

### 4. 获取小红书 Cookie

1. 用 Chrome 浏览器登录小红书网页版：https://www.xiaohongshu.com
2. 按 `F12` 打开开发者工具，点顶部的 `Network`（网络）标签
3. 刷新页面，在请求列表里随便点一个发往 `xiaohongshu.com` 的请求
4. 在右侧 `Headers`（标头）里找到 `Request Headers` 下的 `Cookie`，把整行值复制下来
5. 粘贴到 `XHS_COOKIE` 这个 Secret 里

注意：Cookie 一般几周到几个月会过期。过期后脚本会往钉钉群推一条"抓取失败"的提醒，届时按上面步骤重新抓一次 Cookie 更新 Secret 即可。

### 5. 获取账号 ID

打开你要监控的华莱士官方小红书主页，网址形如：

```
https://www.xiaohongshu.com/user/profile/5f8a2b3c000000000101abc2
```

最后那串 24 位字符就是 `XHS_USER_ID`，复制下来。

### 6. 测试

在仓库页面点 `Actions` 标签 → 左侧选 `华莱士总部小红书更新监控` → 右侧点 `Run workflow` → 再点绿色按钮 `Run workflow`。

首次运行会推送一条"监控已启动"的消息到钉钉群，并把当前已有的笔记记录下来（不会推一堆历史笔记）。之后每 45 分钟自动检查，有新笔记才会推送。

### 7. 钉钉机器人安全设置

如果钉钉群机器人设置的是"加签"安全方式，需要把签名密钥也配到脚本里；如果是"自定义关键词"，确保关键词包含"华莱士"三个字（脚本推送标题里已包含）。最简单的做法是建机器人时选"自定义关键词"并填 `华莱士`。

## 常见问题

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
