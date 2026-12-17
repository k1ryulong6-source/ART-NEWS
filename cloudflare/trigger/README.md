# Cloudflare 定时触发器

GitHub 自己的定时排程经常晚好几个小时才启动，甚至不启动（2026-12-10 至 17 日，每 30 分钟一次的翻译只启动了 11 次）。这个免费的 Cloudflare Worker 按时调用 GitHub 的「手动运行」接口：

- 每 2 小时第 15 分（UTC）启动「Refresh cultural news」采集，采集完成后照旧自动接着翻译和发布。
- 每小时第 5、35 分（UTC）启动「Automatic full-text translation」一批翻译。
- 如果同一个工作流已在运行或排队，或者采集正在进行，这一次就跳过，不叠加排队。

它只调用这个仓库的 GitHub Actions 接口，不调用任何翻译模型，也不改仓库数据。请求、批次和费用上限都由仓库原有设置管理，不会提高。GitHub 原来的排程保留作后备。

## 设置步骤

### 1. 在 GitHub 建一个只能操作本仓库工作流的令牌

1. 打开 GitHub → 右上角头像 → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token。
2. Token name 填 `intermission-trigger`；Expiration 选一个你记得住的期限（到期后需要按同样步骤换新令牌）。
3. Repository access 选 **Only select repositories**，只选 `ART-NEWS`。
4. Permissions → Repository permissions 里，只把 **Actions** 设为 **Read and write**，其他保持 No access（Metadata 会自动设为只读）。
5. 点 Generate token，复制令牌。它只显示这一次，不要发到聊天、邮件或任何文件里。

这个令牌能启动、取消和重跑本仓库的工作流，不能读写代码和数据，也碰不到你的其他仓库。

### 2. 在 Cloudflare 建 Worker

1. 打开 Cloudflare 控制台 → Workers & Pages → Create → Create Worker，名字填 `intermission-trigger`，点 Deploy。
2. 点 Edit code，把编辑器里的内容全部换成本目录 `worker.js` 的内容，点 Deploy。
3. 回到这个 Worker 的 Settings → Variables and Secrets → Add：类型选 **Secret**，名称 `GITHUB_TOKEN`，值粘贴第 1 步的令牌，保存。
4. Settings → Trigger Events（或 Triggers）→ Add → Cron Triggers，分别添加两条：
   - `15 */2 * * *`
   - `5,35 * * * *`

免费账号最多 5 条定时触发，这里用 2 条。

### 3. 确认生效

等到下一个整点后的第 5 或第 35 分钟，在 GitHub 仓库的 Actions 页面应能看到一条由你本人账号手动触发（workflow_dispatch）的「Automatic full-text translation」。Cloudflare 里这个 Worker 的 Logs 会记录每次结果：`dispatched` 是已启动，`skipped_already_running` 是已有同类运行而跳过。

若日志出现 `github_http_401` 或 `github_http_403`，说明令牌过期或权限不对，按第 1 步重建令牌，再按第 2 步第 3 点替换 Secret。

### 停用

在 Cloudflare 删除这两条 Cron Trigger 或删除 Worker，并在 GitHub 删除这个令牌即可，GitHub 原来的排程照旧运行。

也可以用命令行部署：在本目录运行 `npx wrangler deploy`，再运行 `npx wrangler secret put GITHUB_TOKEN` 输入令牌。
