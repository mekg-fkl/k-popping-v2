# Douyin Script Workflow V2 说明文档

## 1. 工作流目标

`douyin_script_workflow_v2.json` 是一个面向 K-pop 资讯短视频的自动化流水线，目标是把“抓资讯 -> 生成口播 -> 学爆款风格 -> 生成剪映草稿 -> 发飞书通知”串成一条可定时运行的流程。

该工作流主要完成以下事情：

- 定时抓取最新 K-pop 新闻与素材
- 用 DeepSeek 生成适合短视频口播的文案
- 读取并分析爆款公开视频样本
- 把本轮样本分析结果写入风格记忆
- 将新闻、素材与风格记忆合成剪映草稿数据
- 调用本地 Python 脚本生成剪映草稿目录
- 把结果通知到飞书群

---

## 2. 运行前提

### 2.1 Docker 挂载约定

当前项目的 n8n 运行在 Docker 中，项目目录被挂载到容器内：

- 宿主机项目目录 -> `/home/node/app`

因此工作流中的 Python 节点都使用容器内路径，例如：

- `/home/node/app/main.py`
- `/home/node/app/style_learning.py`
- `/home/node/app/generate_draft.py`
- `/home/node/app/data/viral_video_seeds.json`

### 2.2 关键依赖

当前 Docker 环境已经包含：

- `python3`
- `ffmpeg`
- `requests`
- `beautifulsoup4`
- `lxml`
- `Pillow`
- `yt-dlp`

### 2.3 需要在 n8n 中配置的内容

你需要在 n8n 中确保以下配置正确：

- 飞书机器人 webhook URL
- 工作流已导入最新的 `douyin_script_workflow_v2.json`

### 2.4 DeepSeek Key 配置方式

当前工作流中的 DeepSeek 调用已改为容器内 Python 脚本直连，不再依赖 n8n 的 `HTTP Request` 凭证节点。

可用的两种配置方式如下：

- 方式 1：在项目根目录创建 `.env`，写入 `DEEPSEEK_API_KEY=你的真实 key`
- 方式 2：在 Docker 环境变量中注入 `DEEPSEEK_API_KEY`

项目内已提供示例文件：

- `.env.example`

### 2.5 飞书关键词要求

如果你的飞书机器人设置了自定义关键词 `Kpop`，消息正文里必须包含完全一致的 `Kpop` 字样。

本次已经修复：

- 成功通知中固定包含 `【Kpop 自动视频工作流】`
- 失败/降级通知中固定包含 `【Kpop 自动视频工作流】`
- 两个通知节点都额外输出 `关键词校验：Kpop`

这样无论走成功分支还是 fallback 分支，都能命中飞书关键词校验。

---

## 3. 总体流程图

### 3.1 成功分支

`Schedule Trigger`
-> `Fetch News (Python)`
-> `Parse Output`
-> `Check Status`
-> `AI Rewrite (DeepSeek API)`
-> `Read Viral Seeds`
-> `Parse Viral Seeds`
-> `Fetch Viral Samples (Python)`
-> `Parse Viral Samples`
-> `Agent: Analyze Viral Editing Logic`
-> `Parse Viral Blueprint`
-> `Learn Viral Style Memory (Python)`
-> `Parse Style Memory`
-> `Agent: Merge News And Viral Blueprint`
-> `Generate Jianying Draft (Python)`
-> `Parse Draft Output`
-> `Notify Feishu (Success)`

### 3.2 失败/降级分支

`Schedule Trigger`
-> `Fetch News (Python)`
-> `Parse Output`
-> `Check Status`
-> `Notify Feishu (Fallback)`

---

## 4. 节点逐步说明

## 4.1 `Schedule Trigger`

### 功能

定时启动整个工作流。

### 当前逻辑

- 按固定时间间隔触发
- 当前配置为每 60 分钟执行一次

### 输出

- 仅作为触发信号

---

## 4.2 `Fetch News (Python)`

### 功能

调用本地 Python 主入口脚本抓取 K-pop 新闻、分析结果并尽量下载可用素材。

### 调用命令

```bash
python3 /home/node/app/main.py --threshold 6 --download
```

### 逻辑

- 执行 `main.py`
- 抓取新闻源
- 做基础分析与筛选
- 尝试下载相关新闻图片或视频
- 输出结构化 JSON

### 关键输出字段

- `status`
- `news_items`
- `ranked_items`
- `candidate_clips`
- `asset_summary`
- `content`

### 备注

- `--download` 表示会下载素材
- `--threshold 6` 表示只有分数达到阈值的内容才更可能进入后续流程

---

## 4.3 `Parse Output`

### 功能

把 `Fetch News (Python)` 的标准输出字符串解析为 JSON。

### 逻辑

- 从 `items[0].json.stdout` 读取 Python 输出
- 尝试 `JSON.parse`
- 如果解析失败，构造一个统一的错误兜底对象

### 作用

- 保证后续节点拿到稳定结构
- 即使 Python 脚本异常，也能继续进入 fallback 通知分支

---

## 4.4 `Check Status`

### 功能

根据 `Parse Output` 的 `status` 决定流程走向。

### 分支规则

- `status === success`：进入完整视频生成链路
- 否则：直接进入 `Notify Feishu (Fallback)`

### 设计目的

避免在新闻抓取失败、无新内容或解析异常时继续调用大量 AI 与生成节点。

---

## 4.5 `AI Rewrite (DeepSeek API)`

### 功能

用 DeepSeek 把结构化新闻数据整理成适合短视频口播的文案。

### 输入

- `asset_summary`
- `candidate_clips`
- `ranked_items`

### 输出目标

模型需返回 JSON，包含：

- `voiceover_script`
- `headline_hook`
- `selected_news`
- `asset_needs`

### 设计意图

- 把抓取结果变成适合抖音/短视频的信息表达方式
- 为后续分镜合成提供语义基础

---

## 4.6 `Read Viral Seeds`

### 功能

读取爆款样本种子库文件。

### 读取文件

- `/home/node/app/data/viral_video_seeds.json`

### 逻辑

- 用 Python 读取本地 JSON
- 输出原始种子数据

### 作用

作为“爆款剪辑风格分析 Agent”的样本入口。

---

## 4.7 `Parse Viral Seeds`

### 功能

解析种子 JSON，并计算当前有效样本数。

### 逻辑

- 统计各平台中 `active !== false` 的样本条数
- 输出：
  - `seeds`
  - `seed_count`

### 作用

把输入样本规模显式传给后续分析节点。

---

## 4.8 `Fetch Viral Samples (Python)`

### 功能

对种子库中的公开视频链接做元数据采集。

### 调用命令

```bash
PYTHONPATH=/home/node/app python3 -c "import json; from scraper import NewsScraper; print(json.dumps(NewsScraper().collect_viral_video_samples('/home/node/app/data/viral_video_seeds.json'), ensure_ascii=False))"
```

### 逻辑

- 从种子库读取链接
- 调用 `scraper.py` 中的样本采集逻辑
- 获取公开视频基础信息，例如：
  - 标题
  - 描述
  - 作者
  - 标签
  - 缩略图
  - 时长

### 作用

把“样本链接”升级成“可分析的样本元数据”。

---

## 4.9 `Parse Viral Samples`

### 功能

解析样本采集脚本输出。

### 输出

- `status`
- `sample_count`
- `samples`

### 作用

为后续爆款风格分析提供稳定结构化输入。

---

## 4.10 `Agent: Analyze Viral Editing Logic`

### 功能

调用 DeepSeek，对公开样本进行“爆款剪辑风格归纳”。

### 输入

- `seed_count`
- `samples`

### 输出目标

模型需返回 JSON，包含：

- `hook_patterns`
- `shot_rhythm`
- `caption_style`
- `transition_style`
- `music_style`
- `ending_cta_style`
- `douyin_clip_blueprint`

### 设计意图

让模型总结：

- 开头钩子怎么写
- 镜头节奏多快
- 字幕风格是什么
- 转场如何组织
- 结尾 CTA 怎么收束

---

## 4.11 `Parse Viral Blueprint`

### 功能

把上一节点的 LLM 输出解析成结构化蓝图。

### 逻辑

- 从 `choices[0].message.content` 读取文本
- 尝试解析为 JSON
- 若失败则输出空结构并记录 `parse_error`

### 作用

避免后续学习节点因模型格式波动直接报错。

---

## 4.12 `Learn Viral Style Memory (Python)`

### 功能

把本轮爆款样本分析结果写入历史风格记忆库。

### 调用脚本

- `/home/node/app/style_learning.py`

### 输入

- 本轮蓝图分析结果
- 本轮原始样本列表
- 风格记忆文件路径

### 写入文件

- `/home/node/app/data/viral_style_memory.json`

### 作用

让流程不是“只分析这一轮”，而是能持续累积风格认知。

---

## 4.13 `Parse Style Memory`

### 功能

解析风格学习脚本输出。

### 输出

- `status`
- `style_memory`
- `total_learning_rounds`
- `total_samples_seen`

### 作用

把“历史风格知识库”的状态显式暴露给后续编排节点和飞书通知节点。

---

## 4.14 `Agent: Merge News And Viral Blueprint`

### 功能

把新闻脚本、候选素材、本轮爆款蓝图、历史风格记忆合并为剪映草稿 JSON。

### 输入

- `news_script`
- `current_viral_blueprint`
- `learned_style_memory`
- `total_learning_rounds`
- `candidate_clips`
- `ranked_items`
- `asset_summary`

### 输出目标

模型需生成 JSON，至少包含：

- `draft_title`
- `cover_text`
- `subtitle_style`
- `segments`

其中 `segments` 每项需包含：

- `id`
- `title`
- `script`
- `subtitle`
- `asset_path`
- `asset_type`
- `duration_ms`

### 设计意图

这是整个流程里“内容编排”最核心的一步：

- 新闻负责内容
- 素材负责画面
- 当前爆款样本负责新鲜打法
- 历史风格记忆负责稳定复用

---

## 4.15 `Generate Jianying Draft (Python)`

### 功能

调用本地 Python 脚本，把 AI 生成的分镜 JSON 写成剪映草稿目录。

### 调用命令

```bash
python3 /home/node/app/generate_draft.py --data '...json...' --output '/home/node/app/kpop_news_mvp/local_drafts'
```

### 输出目录

- `/home/node/app/kpop_news_mvp/local_drafts`

### 生成结果

每次会生成一个草稿文件夹，通常包含：

- `draft_meta_info.json`
- `draft_content.json`

### 作用

把纯文本/JSON 层面的分镜方案落地成可供剪映进一步消费的草稿结构。

---

## 4.16 `Parse Draft Output`

### 功能

解析草稿生成脚本的输出结果。

### 输出

- `status`
- `draft_path`
- `draft_name`
- `segment_count`
- `warnings`

### 作用

为最终通知节点提供可读的草稿结果摘要。

---

## 4.17 `Notify Feishu (Success)`

### 功能

在完整流程成功跑通后，把核心结果发送到飞书。

### 发送内容

- 固定关键词头部：`【Kpop 自动视频工作流】`
- 关键词校验行：`关键词校验：Kpop`
- 口播稿
- 本轮爆款模板
- 学习轮次
- 累计样本数
- 历史风格记忆
- 剪映草稿路径
- 分镜数量
- 素材摘要

### 为什么这一步要固定输出 `Kpop`

因为飞书机器人启用了自定义关键词，若消息正文没有出现精确的 `Kpop`，飞书会直接拦截消息，不会投递到群里。

---

## 4.18 `Notify Feishu (Fallback)`

### 功能

在新闻抓取失败、无新数据或流程提前退出时，发送简化版通知。

### 发送内容

- 固定关键词头部：`【Kpop 自动视频工作流】`
- 关键词校验行：`关键词校验：Kpop`
- `Parse Output` 生成的基础结果说明
- “当前流程已跳过爆款分析 Agent/剪映草稿生成” 的提示

### 设计意图

即使这轮没有进入完整视频生成，也要有一条明确通知告诉你发生了什么。

---

## 5. 数据流逻辑

## 5.1 内容流

新闻内容主线如下：

- `main.py` 产出候选新闻与素材摘要
- `AI Rewrite` 负责变成适合短视频的表达
- `Merge News And Viral Blueprint` 负责进一步组织成视频分镜

## 5.2 风格流

爆款风格主线如下：

- 种子库提供入口
- 样本采集节点提取公开视频元数据
- DeepSeek 总结本轮爆款规律
- `style_learning.py` 把规律沉淀进历史记忆

## 5.3 生成流

视频生成主线如下：

- 新闻脚本 + 爆款蓝图 + 历史记忆
- 生成结构化 `segments`
- `generate_draft.py` 输出剪映草稿目录

---

## 6. 飞书不回消息的排查顺序

如果飞书仍然没有消息，按下面顺序排查：

### 6.1 检查关键词

确认消息正文中是否包含精确的 `Kpop`。

本工作流当前已经固定包含：

- `【Kpop 自动视频工作流】`
- `关键词校验：Kpop`

### 6.2 检查 webhook URL

确认 n8n 节点中的 `url` 已替换为真实飞书 webhook 地址，而不是占位字符串：

- `YOUR_FEISHU_WEBHOOK_URL`

### 6.3 检查节点响应

在 n8n 中点开 `Notify Feishu (Success)` 或 `Notify Feishu (Fallback)` 节点，看 HTTP 响应：

- 若是关键词问题，飞书通常会返回关键词校验失败
- 若是 webhook 错误，通常会返回 URL 或 token 相关错误

### 6.4 检查分支是否真的走到通知节点

看本次执行是否进入：

- `Notify Feishu (Success)`，或
- `Notify Feishu (Fallback)`

如果前面节点失败且中断，通知节点可能根本没执行。

### 6.5 检查代理/网络

如果 webhook 正确、关键词也命中，但仍失败，检查：

- n8n 容器是否能访问外网
- 是否有代理、DNS 或防火墙拦截

---

## 7. 建议的后续优化

可以继续做以下增强：

- 给飞书通知节点加响应码与响应体日志记录
- 给失败分支增加更明确的错误分类
- 给爆款风格学习加入权重机制
- 给样本种子库增加自动扩样逻辑
- 将草稿输出再细化为更贴近真实剪映工程结构

---

## 8. 相关文件

核心文件如下：

- `n8n_workflows/douyin_script_workflow_v2.json`
- `main.py`
- `scraper.py`
- `media_processor.py`
- `style_learning.py`
- `generate_draft.py`
- `data/viral_video_seeds.json`
- `data/viral_style_memory.json`
