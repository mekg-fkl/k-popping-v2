# n8n 小红书自动发布（飞书通知版）配置教程

本教程将指导您如何在 n8n 中导入并配置 **DeepSeek + 飞书** 的自动化工作流。

## 1. 准备工作
- **DeepSeek API Key**: 从 [DeepSeek 开放平台](https://platform.deepseek.com/) 获取。
- **飞书 Webhook 地址**: 在飞书群组中添加“自定义机器人”，并复制 Webhook URL。
- **n8n Workflow 文件**: 项目目录下的 `n8n_workflows/feishu_xhs_workflow.json`。

## 2. 导入工作流
1. 打开 n8n 界面 (http://localhost:5678)。
2. 点击右上角的菜单图标 (三条杠) -> **Import from File**。
3. 选择 `n8n_workflows/feishu_xhs_workflow.json` 文件导入。
4. 您将看到三个节点：`Fetch News (Python)`, `Generate Copy (DeepSeek)`, `Notify Feishu`。

## 3. 配置 DeepSeek 节点
1. 双击 **Generate Copy (DeepSeek)** 节点。
2. 在 **Authentication** 部分，点击 **Select Credential** -> **Create New**。
3. 选择类型为 **Header Auth**。
4. 在弹出的窗口中填写：
   - **Name**: `DeepSeek API`
   - **Header Name**: `Authorization`
   - **Value**: `Bearer sk-xxxxxxxxxxxxxxxx` (注意 `Bearer ` 前缀和空格，后面是您的 API Key)
5. 点击 **Save**。

## 4. 配置飞书节点
1. 双击 **Notify Feishu** 节点。
2. 找到 **URL** 字段。
3. 将 `YOUR_FEISHU_WEBHOOK_URL` 替换为您真实的飞书机器人 Webhook 地址。
   - 例如：`https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`
4. **重要**：确保您的飞书机器人安全设置中勾选了“自定义关键词”，并添加了 **"Kpop"** 或 **"小红书"** 关键词（我们的 Prompt 会自动生成包含这些词的内容）。

## 5. 测试运行
1. 点击底部的 **Execute Workflow** 按钮。
2. 观察节点执行情况：
   - Python 节点应抓取新闻并输出 JSON。
   - DeepSeek 节点应根据新闻生成文案。
   - 飞书节点应向您的群组发送一条卡片消息。
3. 打开飞书，确认是否收到排版精美的通知。

## 6. 激活自动运行
1. 测试无误后，点击右上角的 **Active** 开关将其打开。
2. 现在，n8n 将每小时（默认设置）自动检查新闻并通知您。
