# 2027届计算机校招信息看板（自动更新）

面向**计算机专业及计算机可投递岗位**的校园招聘自动更新信息看板，采用**零依赖 Python 3.12 + 静态前端 + GitHub Actions + Cloudflare Pages** 架构，免费、免备案即可绑定子域名（如 `zhaopin.baofulc2027.top`）上线。

## 核心特性

- **单位性质清晰分级**：一级区分 `央企` / `国企` / `事业单位` / `私企/民企` / `外企` / `其他`，内置权威企业字典表 + AI/关键词自动识别。
- **实时投递状态机**：按北京时间（UTC+8）自动计算 `可投递` / `7天内即将截止` / `即将开启` / `已截止` / `待核实`，首页默认勾选「仅看当前可投递」。
- **投递链接与截止时间全兼容**：同时支持官网直投 URL、事业单位/科研院所**邮箱投递一键复制（带推荐邮件主题）**以及**原公告链接**核对；内置每日链接失效自动巡检。
- **AI 公告清洗与本地收录台**：默认对接 `https://newapi.dragon3api.com/v1`，支持批量自动清洗外部数据源，也可通过本地专属工作台（`http://127.0.0.1:8080/admin.html`，位于 `local_tools/admin.html`，不会发布到线上）粘贴任意公告一键解析入库。

---

## 一、本地运行与预览

```powershell
# 1. 初始化/更新站点数据（site/data/jobs.json, rss.xml, sitemap.xml）
python crawler/run_pipeline.py --seed-demo

# 2. 启动本地预览服务器
python server.py --port 8080
```

- 信息看板预览：`http://127.0.0.1:8080/`
- 本地 AI 公告收录台：`http://127.0.0.1:8080/admin.html`
- 测试 AI 接口提取：`python crawler/test_llm.py`

---

## 二、接入真实招聘数据源

项目不写死任何具体抓取网址，支持在 `crawler/sources_config.json` 中自由配置 6 类数据源（把 `"enabled"` 改为 `true` 即可生效）：
- `markdown_table`：GitHub 开源校招汇总 Markdown 表格
- `html_list`：高校就业网 / 央国企与事业单位招聘公告栏
- `greenhouse` / `lever`：外企与科技公司官方公开 ATS JSON 接口
- `rss`：公开 RSS / Atom / RSSHub 订阅源
- `json`：任意公开 JSON 校招接口

手工或 AI 粘贴收录的岗位保存在 `crawler/data/manual_jobs.json`，会自动随管道合并发布。

---

## 三、Cloudflare Pages + GitHub Actions 上线步骤（绑定 `zhaopin.baofulc2027.top`）

### 第 1 步：推送代码到 GitHub
在 GitHub 新建一个仓库（例如 `baofulc2027-jobs`），然后在项目目录运行：
```powershell
git remote add origin https://github.com/<你的用户名>/baofulc2027-jobs.git
git branch -M main
git push -u origin main
```
> 注意：`.env` 与 `data/jobs.db` 均已加入 `.gitignore`，你的 API Key **绝对不会**被上传到 GitHub。

### 第 2 步：在 GitHub 配置自动更新环境变量
打开仓库 **Settings → Secrets and variables → Actions**：
- **Secrets（机密）**：新增 `LLM_API_KEY`（填入你的 `newapi.dragon3api.com` 密钥）
- **Variables（普通变量）**：
  - `SITE_URL` = `https://zhaopin.baofulc2027.top`
  - `LLM_BASE_URL` = `https://newapi.dragon3api.com/v1`
  - `LLM_MODEL` = `deepseek-v4.1-flash-1214`（或你选用的其他模型）

配置完成后，`.github/workflows/auto-update.yml` 会每 4 小时自动运行抓取、AI 清洗与链接失效检测，并将更新后的 `site/data/jobs.json`、`site/rss.xml` 提交到仓库。

### 第 3 步：在 Cloudflare Pages 部署并绑定子域名
1. 登录 [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages** → **Create** → **Pages** → **Connect to Git**，选择 `baofulc2027-jobs`。
2. 构建配置填写：
   - **Framework preset**：`None`
   - **Build command**：留空
   - **Build output directory**：`site`
3. 点击 **Save and Deploy**，几十秒后即可获得免费测试域名 `*.pages.dev`。
4. 进入该项目的 **Custom domains** → 点击 **Set up a custom domain**，输入 `zhaopin.baofulc2027.top`：
   - 如果 `baofulc2027.top` 的 DNS 已托管在 Cloudflare，会自动添加 `CNAME` 并签发 HTTPS 证书；
   - 如果域名 DNS 仍在阿里云/腾讯云等注册商，只需在注册商 DNS 控制台添加 **1 条 `CNAME` 记录**：主机记录 `zhaopin`，记录值填 Cloudflare 给出的 `<你的项目>.pages.dev`（不影响主域名 `baofulc2027.top`）。
