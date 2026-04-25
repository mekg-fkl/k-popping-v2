# K-pop News MVP - 市场需求检验工具

这是一个用于检验K-pop数据中心市场需求的最小可行性产品 (MVP)。
该工具能够每日自动抓取权威K-pop消息源（目前以Soompi RSS为例），并通过关键词权重系统筛选出重要新闻。

## 功能特点

1.  **自动抓取**: 自动从RSS源获取最新K-pop新闻。
2.  **权重分析**: 基于关键词（如 "Comeback", "Debut", "Breaking"）和艺人列表自动评分。
3.  **自动过滤**: 仅展示达到特定重要性阈值的新闻。
4.  **持续运行**: 脚本设计为后台持续运行模式，可按设定间隔（如每小时）检查更新。
5.  **历史去重**: 自动记录已抓取的新闻，避免重复提醒。

## 安装与运行

### 1. 环境准备
确保已安装 Python 3。

```bash
# 如果使用虚拟环境 (推荐)
python3 -m venv venv
source venv/bin/activate

# 安装依赖
pip install -r requirements.txt
```

### 2. 运行
```bash
python3 main.py
```
程序将启动并每隔60秒（默认演示设置）检查一次新闻。
*注意：在生产环境中，建议将 `main.py` 中的 `CHECK_INTERVAL` 设置为 3600 (1小时) 或更长。*

## 文件结构

*   `main.py`: 主程序，负责调度循环和日志记录。
*   `scraper.py`: 负责网络请求和XML/RSS解析。包含错误处理和Mock数据回退机制。
*   `analyzer.py`: 核心分析逻辑，包含权重配置 (`self.weights`)。
*   `data/`: 存储抓取历史记录 (`news_history.json`)。

## 如何利用此工具检验市场需求？

1.  **观察高分新闻**: 运行几天，观察哪些类型的新闻得分最高（如"Breaking", "Dating Rumors" vs "Comeback"）。
2.  **调整权重**: 根据你对市场的理解，修改 `analyzer.py` 中的 `self.weights`，看能否筛选出真正有价值的信息。
3.  **人工验证**: 将筛选出的新闻发布到社交媒体（Twitter/Weibo/小红书），观察用户互动率。如果自动化筛选的内容受到欢迎，证明"K-pop数据中心"的筛选服务有市场价值。

## 自定义配置

在 `analyzer.py` 中，你可以添加更多艺人或关键词：

```python
self.weights = {
    'keywords': {
        'concert': 6,
        'scandal': 8,
        ...
    },
    'artists': {
        'new_group_name': 4,
        ...
    }
}
```
