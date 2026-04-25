import json
from pathlib import Path


PARSE_OUTPUT_CODE = r"""const RESULT_MARKER = '__N8N_MAIN_RESULT__';

function extractJsonPayload(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;

  try {
    return JSON.parse(raw);
  } catch (e) {}

  const lines = raw.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  for (let i = lines.length - 1; i >= 0; i--) {
    const line = lines[i];
    if (!line.startsWith('{')) continue;
    try {
      return JSON.parse(line);
    } catch (e) {}
  }

  const startIndexes = [];
  const endIndexes = [];
  for (let i = 0; i < raw.length; i++) {
    if (raw[i] === '{') startIndexes.push(i);
    if (raw[i] === '}') endIndexes.push(i);
  }

  for (let s = startIndexes.length - 1; s >= 0; s--) {
    for (let e = endIndexes.length - 1; e >= 0; e--) {
      const start = startIndexes[s];
      const end = endIndexes[e];
      if (end <= start) continue;
      const candidate = raw.slice(start, end + 1);
      try {
        return JSON.parse(candidate);
      } catch (err) {}
    }
  }

  return null;
}

function extractMarkedPayload(text) {
  const raw = String(text || '');
  if (!raw) return null;
  const markerIndex = raw.lastIndexOf(RESULT_MARKER);
  if (markerIndex === -1) return null;
  const markedText = raw.slice(markerIndex + RESULT_MARKER.length).trim();
  if (!markedText) return null;

  const firstLine = markedText.split(/\r?\n/).map(line => line.trim()).find(Boolean);
  if (firstLine) {
    try {
      return JSON.parse(firstLine);
    } catch (e) {}
  }

  return extractJsonPayload(markedText);
}

try {
  const stdout = items[0].json.stdout || '';
  const stderr = items[0].json.stderr || '';
  const output = extractMarkedPayload(stdout) || extractMarkedPayload(stderr) || extractJsonPayload(stdout) || extractJsonPayload(stderr);

  if (!output) {
    throw new Error('未找到可解析的 JSON 输出（含标记结果）');
  }

  return [{ json: output }];
} catch (e) {
  return [{
    json: {
      status: 'error',
      msg_type: 'text',
      content: { text: 'Parse Output 失败: ' + e.message },
      news_items: [],
      ranked_items: [],
      candidate_clips: [],
      asset_summary: {},
    }
  }];
}"""


GENERIC_PARSE_CODE = r"""function extractJsonPayload(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch (e) {}
  const startIndexes = [];
  const endIndexes = [];
  for (let i = 0; i < raw.length; i++) {
    if (raw[i] === '{') startIndexes.push(i);
    if (raw[i] === '}') endIndexes.push(i);
  }
  for (let s = startIndexes.length - 1; s >= 0; s--) {
    for (let e = endIndexes.length - 1; e >= 0; e--) {
      const start = startIndexes[s];
      const end = endIndexes[e];
      if (end <= start) continue;
      try {
        return JSON.parse(raw.slice(start, end + 1));
      } catch (err) {}
    }
  }
  return null;
}

try {
  const output = extractJsonPayload(items[0].json.stdout || '') || extractJsonPayload(items[0].json.stderr || '');
  if (!output) throw new Error('未找到可解析的 JSON 输出');
  return [{ json: output }];
} catch (e) {
  return [{ json: { status: 'error', warnings: ['Parse failed: ' + e.message] } }];
}"""


PARSE_MATERIAL_CODE = r"""function extractJsonPayload(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch (e) {}
  const startIndexes = [];
  const endIndexes = [];
  for (let i = 0; i < raw.length; i++) {
    if (raw[i] === '{') startIndexes.push(i);
    if (raw[i] === '}') endIndexes.push(i);
  }
  for (let s = startIndexes.length - 1; s >= 0; s--) {
    for (let e = endIndexes.length - 1; e >= 0; e--) {
      const start = startIndexes[s];
      const end = endIndexes[e];
      if (end <= start) continue;
      try {
        return JSON.parse(raw.slice(start, end + 1));
      } catch (err) {}
    }
  }
  return null;
}

try {
  const output = extractJsonPayload(items[0].json.stdout || '') || extractJsonPayload(items[0].json.stderr || '');
  if (!output) throw new Error('未找到可解析的 JSON 输出');
  return [{ json: output }];
} catch (e) {
  return [{
    json: {
      status: 'error',
      selected_news_count: 0,
      collected_news: [],
      candidate_clips: [],
      asset_summary: {},
      warnings: ['Material parse failed: ' + e.message],
    }
  }];
}"""


PARSE_EDITING_CODE = r"""function extractJsonPayload(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch (e) {}
  const startIndexes = [];
  const endIndexes = [];
  for (let i = 0; i < raw.length; i++) {
    if (raw[i] === '{') startIndexes.push(i);
    if (raw[i] === '}') endIndexes.push(i);
  }
  for (let s = startIndexes.length - 1; s >= 0; s--) {
    for (let e = endIndexes.length - 1; e >= 0; e--) {
      const start = startIndexes[s];
      const end = endIndexes[e];
      if (end <= start) continue;
      try {
        return JSON.parse(raw.slice(start, end + 1));
      } catch (err) {}
    }
  }
  return null;
}

try {
  const output = extractJsonPayload(items[0].json.stdout || '') || extractJsonPayload(items[0].json.stderr || '');
  if (!output) throw new Error('未找到可解析的 JSON 输出');
  if (!output.draft || !Array.isArray(output.draft.segments)) {
    throw new Error('编辑 Agent 未返回有效 draft');
  }
  return [{ json: output }];
} catch (e) {
  return [{
    json: {
      status: 'error',
      agent_mode: 'parse_error',
      draft: {
        draft_title: 'KPOP_News_Auto_Edit',
        cover_text: '编辑 Agent 解析失败',
        subtitle_style: {},
        transition_style: {},
        audio_strategy: {},
        segments: [],
      },
      warnings: ['Editing agent parse failed: ' + e.message],
    }
  }];
}"""


PARSE_AGENT1_CODE = r"""function extractJsonPayload(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch (e) {}
  const startIndexes = [];
  const endIndexes = [];
  for (let i = 0; i < raw.length; i++) {
    if (raw[i] === '{') startIndexes.push(i);
    if (raw[i] === '}') endIndexes.push(i);
  }
  for (let s = startIndexes.length - 1; s >= 0; s--) {
    for (let e = endIndexes.length - 1; e >= 0; e--) {
      const start = startIndexes[s];
      const end = endIndexes[e];
      if (end <= start) continue;
      try {
        return JSON.parse(raw.slice(start, end + 1));
      } catch (err) {}
    }
  }
  return null;
}

try {
  const stdout = items[0].json.stdout || '';
  const stderr = items[0].json.stderr || '';
  const output = extractJsonPayload(stdout) || extractJsonPayload(stderr) || items[0].json;
  const raw = output.choices?.[0]?.message?.content ?? output.content ?? output;
  const rewritePayload = typeof raw === 'string' ? (extractJsonPayload(raw) || JSON.parse(raw)) : raw;
  if (!rewritePayload || typeof rewritePayload !== 'object') throw new Error('文案草稿不是有效对象');
  if (!Array.isArray(rewritePayload.selected_news)) rewritePayload.selected_news = [];
  if (!Array.isArray(rewritePayload.asset_needs)) rewritePayload.asset_needs = [];
  return [{ json: { status: 'success', rewrite_payload: rewritePayload } }];
} catch (e) {
  return [{
    json: {
      status: 'error',
      rewrite_payload: { voiceover_script: '', headline_hook: '', selected_news: [], asset_needs: [] },
      parse_error: e.message,
      raw_stdout: items[0].json.stdout || '',
      raw_stderr: items[0].json.stderr || '',
    }
  }];
}"""


PARSE_DRAFT_CODE = r"""function extractJsonPayload(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch (e) {}
  const start = raw.indexOf('{');
  const end = raw.lastIndexOf('}');
  if (start !== -1 && end > start) {
    try {
      return JSON.parse(raw.slice(start, end + 1));
    } catch (err) {}
  }
  return null;
}

try {
  const output = extractJsonPayload(items[0].json.stdout || '') || extractJsonPayload(items[0].json.stderr || '');
  if (!output) throw new Error('未找到可解析的 JSON 输出');
  return [{ json: output }];
} catch (e) {
  return [{ json: { status: 'error', draft_path: '', draft_name: '', segment_count: 0, warnings: ['Draft parse failed: ' + e.message] } }];
}"""


SUCCESS_BODY = r"""={{ JSON.stringify((() => {
  const feishuKeyword = String($env.FEISHU_BOT_KEYWORD || 'Kpop').trim();
  const rewrite = $('Parse Agent1 Script').item.json.rewrite_payload || {};
  const materials = $('Parse Material Collection').item.json || {};
  const editing = $('Parse Editing Agent').item.json || {};
  const warnings = []
    .concat(Array.isArray(materials.warnings) ? materials.warnings : [])
    .concat(Array.isArray(editing.warnings) ? editing.warnings : [])
    .concat(Array.isArray($json.warnings) ? $json.warnings : [])
    .filter(Boolean);
  const selectedNews = Array.isArray(rewrite.selected_news) ? rewrite.selected_news : [];
  const actualNews = Array.isArray($json.actual_news) ? $json.actual_news : [];
  const finalNews = actualNews.length ? actualNews : selectedNews;
  const newsLines = finalNews.map((item, index) => {
    if (typeof item === 'string') return `${index + 1}. ${item}`;
    const title = item?.title || item?.headline || `新闻${index + 1}`;
    const link = item?.link || item?.url || '无链接';
    const newsId = item?.news_id ? ` [${item.news_id}]` : '';
    return `${index + 1}. ${title}${newsId}\n   ${link}`;
  });
  const warningLines = warnings.length ? ['警告:', ...warnings.slice(0, 8).map((item, index) => `${index + 1}. ${item}`)] : ['警告: 无'];
  return {
    msg_type: 'text',
    content: {
      text: [
        '【Kpop 自动视频工作流】',
        feishuKeyword,
        `关键词校验：${feishuKeyword}`,
        '',
        '架构: 新闻抓取 -> Agent1 文案 -> 全网素材抓取 -> 剪辑 Agent -> 结果通知',
        `文案钩子: ${rewrite.headline_hook || '无'}`,
        `草稿名称: ${$json.draft_name || '无'}`,
        `草稿路径: ${$json.draft_path || '无'}`,
        `分镜数量: ${$json.segment_count || 0}`,
        `素材新闻数: ${materials.selected_news_count || 0}`,
        `下载视频数: ${materials.asset_summary?.downloaded_video_count || 0}`,
        `下载图片数: ${materials.asset_summary?.downloaded_image_count || 0}`,
        `第四步 Agent 模式: ${editing.agent_mode || 'unknown'}`,
        `第四步 Agent 模型: ${editing.model_used || 'fallback'}`,
        `学习轮次: ${editing.total_learning_rounds || 0}`,
        '',
        '最终入稿新闻:',
        ...(newsLines.length ? newsLines : ['无']),
        '',
        ...warningLines
      ].join('\n')
    }
  };
})()) }}"""


FALLBACK_BODY = r"""={{ JSON.stringify((() => {
  const feishuKeyword = String($env.FEISHU_BOT_KEYWORD || 'Kpop').trim();
  return {
    msg_type: 'text',
    content: {
      text: [
        '【Kpop 自动视频工作流】',
        feishuKeyword,
        `关键词校验：${feishuKeyword}`,
        $('Parse Output').item.json.content.text,
        '',
        '本轮未进入 Agent1 文案、素材抓取、剪辑 Agent 与草稿生成阶段。'
      ].join('\n')
    }
  };
})()) }}"""


workflow = {
    "name": "K-pop News Douyin Script (V2 Agent Pipeline)",
    "nodes": [
        {
            "parameters": {
                "rule": {
                    "interval": [
                        {
                            "field": "minutes",
                            "minutesInterval": 60,
                        }
                    ]
                }
            },
            "id": "schedule-trigger",
            "name": "Schedule Trigger",
            "type": "n8n-nodes-base.scheduleTrigger",
            "typeVersion": 1,
            "position": [200, 340],
        },
        {
            "parameters": {"command": "python3 /home/node/app/main.py --threshold 6"},
            "id": "fetch-news",
            "name": "Step1: Fetch News (Python)",
            "type": "n8n-nodes-base.executeCommand",
            "typeVersion": 1,
            "position": [420, 340],
        },
        {
            "parameters": {"functionCode": PARSE_OUTPUT_CODE},
            "id": "parse-output",
            "name": "Parse Output",
            "type": "n8n-nodes-base.function",
            "typeVersion": 1,
            "position": [640, 340],
        },
        {
            "parameters": {
                "conditions": {
                    "string": [
                        {
                            "value1": "={{ $json.status }}",
                            "operation": "equal",
                            "value2": "success",
                        }
                    ]
                }
            },
            "id": "check-status",
            "name": "Check Status",
            "type": "n8n-nodes-base.if",
            "typeVersion": 1,
            "position": [860, 340],
        },
        {
            "parameters": {
                "command": "={{ 'python3 /home/node/app/deepseek_client.py --soft-fail --payload ' + JSON.stringify(JSON.stringify({ model: 'deepseek-chat', response_format: { type: 'json_object' }, messages: [ { role: 'system', content: '你是 Agent1，负责把 K-pop 新闻抓取结果整理成适合短视频口播的中文文案草稿。输出严格 JSON：voiceover_script、headline_hook、selected_news、asset_needs。selected_news 必须是对象数组，每项包含 news_id、title、link、selection_reason、voiceover_segment、score。请优先选择最适合串成 45-90 秒短视频的新闻，不要伪造素材信息。' }, { role: 'user', content: JSON.stringify({ ranked_items: $json.ranked_items, asset_summary: $json.asset_summary, candidate_clips: $json.candidate_clips }) } ], temperature: 0.7 })) }}",
            },
            "id": "agent1-script",
            "name": "Step2: Agent1 Generate Script",
            "type": "n8n-nodes-base.executeCommand",
            "typeVersion": 1,
            "position": [1080, 160],
        },
        {
            "parameters": {"functionCode": PARSE_AGENT1_CODE},
            "id": "parse-agent1-script",
            "name": "Parse Agent1 Script",
            "type": "n8n-nodes-base.function",
            "typeVersion": 1,
            "position": [1300, 160],
        },
        {
            "parameters": {
                "command": "={{ 'python3 /home/node/app/collect_materials.py --rewrite ' + JSON.stringify(JSON.stringify($json.rewrite_payload || {})) + ' --news-data ' + JSON.stringify(JSON.stringify($('Parse Output').item.json || {})) + ' --download-dir /home/node/app/downloads --max-items 3' }}",
            },
            "id": "collect-materials",
            "name": "Step3: Collect Global Materials",
            "type": "n8n-nodes-base.executeCommand",
            "typeVersion": 1,
            "position": [1520, 160],
        },
        {
            "parameters": {"functionCode": PARSE_MATERIAL_CODE},
            "id": "parse-material-collection",
            "name": "Parse Material Collection",
            "type": "n8n-nodes-base.function",
            "typeVersion": 1,
            "position": [1740, 160],
        },
        {
            "parameters": {
                "command": "={{ 'python3 /home/node/app/editing_agent.py --rewrite ' + JSON.stringify(JSON.stringify($('Parse Agent1 Script').item.json.rewrite_payload || {})) + ' --materials ' + JSON.stringify(JSON.stringify($json || {})) + ' --seeds /home/node/app/data/viral_video_seeds.json --memory /home/node/app/data/viral_style_memory.json --env-file /home/node/app/.env --max-samples 6' }}",
            },
            "id": "editing-agent",
            "name": "Step4: Viral Editing Agent",
            "type": "n8n-nodes-base.executeCommand",
            "typeVersion": 1,
            "position": [1960, 160],
        },
        {
            "parameters": {"functionCode": PARSE_EDITING_CODE},
            "id": "parse-editing-agent",
            "name": "Parse Editing Agent",
            "type": "n8n-nodes-base.function",
            "typeVersion": 1,
            "position": [2180, 160],
        },
        {
            "parameters": {
                "command": "={{ 'python3 /home/node/app/generate_draft.py --data ' + JSON.stringify(JSON.stringify($json.draft || {})) + ' --output /home/node/app/local_drafts' }}",
            },
            "id": "generate-draft",
            "name": "Generate Jianying Draft (Python)",
            "type": "n8n-nodes-base.executeCommand",
            "typeVersion": 1,
            "position": [2400, 160],
        },
        {
            "parameters": {"functionCode": PARSE_DRAFT_CODE},
            "id": "parse-draft-output",
            "name": "Parse Draft Output",
            "type": "n8n-nodes-base.function",
            "typeVersion": 1,
            "position": [2620, 160],
        },
        {
            "parameters": {
                "method": "POST",
                "url": "={{ $env.FEISHU_WEBHOOK_URL }}",
                "sendBody": True,
                "contentType": "raw",
                "rawContentType": "application/json",
                "body": SUCCESS_BODY,
            },
            "id": "notify-feishu-success",
            "name": "Step5: Notify Feishu (Success)",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 3,
            "position": [2840, 160],
        },
        {
            "parameters": {
                "method": "POST",
                "url": "={{ $env.FEISHU_WEBHOOK_URL }}",
                "sendBody": True,
                "contentType": "raw",
                "rawContentType": "application/json",
                "body": FALLBACK_BODY,
            },
            "id": "notify-feishu-fallback",
            "name": "Notify Feishu (Fallback)",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 3,
            "position": [1080, 520],
        },
    ],
    "connections": {
        "Schedule Trigger": {
            "main": [[{"node": "Step1: Fetch News (Python)", "type": "main", "index": 0}]]
        },
        "Step1: Fetch News (Python)": {
            "main": [[{"node": "Parse Output", "type": "main", "index": 0}]]
        },
        "Parse Output": {"main": [[{"node": "Check Status", "type": "main", "index": 0}]]},
        "Check Status": {
            "main": [
                [{"node": "Step2: Agent1 Generate Script", "type": "main", "index": 0}],
                [{"node": "Notify Feishu (Fallback)", "type": "main", "index": 0}],
            ]
        },
        "Step2: Agent1 Generate Script": {
            "main": [[{"node": "Parse Agent1 Script", "type": "main", "index": 0}]]
        },
        "Parse Agent1 Script": {
            "main": [[{"node": "Step3: Collect Global Materials", "type": "main", "index": 0}]]
        },
        "Step3: Collect Global Materials": {
            "main": [[{"node": "Parse Material Collection", "type": "main", "index": 0}]]
        },
        "Parse Material Collection": {
            "main": [[{"node": "Step4: Viral Editing Agent", "type": "main", "index": 0}]]
        },
        "Step4: Viral Editing Agent": {
            "main": [[{"node": "Parse Editing Agent", "type": "main", "index": 0}]]
        },
        "Parse Editing Agent": {
            "main": [[{"node": "Generate Jianying Draft (Python)", "type": "main", "index": 0}]]
        },
        "Generate Jianying Draft (Python)": {
            "main": [[{"node": "Parse Draft Output", "type": "main", "index": 0}]]
        },
        "Parse Draft Output": {
            "main": [[{"node": "Step5: Notify Feishu (Success)", "type": "main", "index": 0}]]
        },
    },
}


path = Path(r"c:\Users\feeLmE\Desktop\k-popping-main\kpop_news_mvp\n8n_workflows\douyin_script_workflow_v2.json")
path.write_text(json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8")
print(path)
