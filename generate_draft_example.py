import argparse
import json
import os
import uuid
import time
from pathlib import Path

# =====================================================================
# 这是一个剪映草稿生成的示例脚本框架
# n8n 工作流中的 Generate Jianying Draft 节点会调用这个脚本
# 推荐使用开源库如 `pyjianying` (https://github.com/Zuoqiu-Yingyi/pyjianying) 
# 或 `JianyingPro-Draft-Creator` 来极大简化 JSON 的拼接过程。
# =====================================================================

def create_jianying_draft(news_data, output_dir):
    """
    根据筛选出的新闻数据，生成剪映草稿目录
    :param news_data: list of dict, 例如 [{'text': '...', 'image_keyword': '...'}]
    """
    draft_id = str(uuid.uuid4()).upper()
    draft_name = f"KPOP_News_{time.strftime('%Y%m%d_%H%M%S')}"
    
    # 1. 创建草稿文件夹
    draft_folder = Path(output_dir) / draft_name
    draft_folder.mkdir(parents=True, exist_ok=True)
    
    # 2. 构造 draft_meta_info.json
    meta_info = {
        "id": draft_id,
        "name": draft_name,
        "tm_draft_create": int(time.time() * 1000),
        "tm_draft_modified": int(time.time() * 1000),
        "draft_fold_path": str(draft_folder),
        "draft_materials_copied_info": {}
    }
    
    with open(draft_folder / "draft_meta_info.json", 'w', encoding='utf-8') as f:
        json.dump(meta_info, f, ensure_ascii=False, indent=2)
        
    # 3. 构造 draft_content.json (最核心的轨道数据)
    # 这里只是一个极简结构示例。实际应用中，你需要：
    # - 下载相关图片或视频素材
    # - 调用 TTS 生成音频
    # - 将图片/视频放入 video 轨道
    # - 将音频放入 audio 轨道
    # - 将文本放入 text 轨道
    draft_content = {
        "id": draft_id,
        "materials": {
            "videos": [],
            "texts": [],
            "audios": []
        },
        "tracks": [
            {
                "id": str(uuid.uuid4()),
                "type": "video",
                "segments": []
            },
            {
                "id": str(uuid.uuid4()),
                "type": "audio",
                "segments": []
            }
        ]
    }
    
    with open(draft_folder / "draft_content.json", 'w', encoding='utf-8') as f:
        json.dump(draft_content, f, ensure_ascii=False, indent=2)
        
    print(f"✅ 草稿生成成功！保存在: {draft_folder}")
    print("👉 请在剪映中打开此草稿进行后期修改和导出。")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate Jianying Draft from News JSON")
    parser.add_argument("--data", type=str, required=True, help="JSON string of filtered news")
    args = parser.parse_args()
    
    try:
        news_list = json.loads(args.data).get("news", [])
    except Exception as e:
        print(f"Failed to parse news data: {e}")
        news_list = []
        
    # 假设宿主机的剪映草稿目录挂载到了容器的 /drafts 目录下
    # macOS 默认草稿路径通常是: ~/Movies/JianyingPro/User Data/Projects/com.lveditor.draft/
    OUTPUT_DRAFTS_DIR = "/drafts" if os.path.exists("/drafts") else "./local_drafts"
    
    create_jianying_draft(news_list, OUTPUT_DRAFTS_DIR)
