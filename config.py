# config.py

# 1. 经典英语 RSS 源（可按需增减）
RSS_FEEDS = [
    {"name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
    {"name": "BBC Business", "url": "https://feeds.bbci.co.uk/news/business/rss.xml"},
    {"name": "BBC Technology", "url": "https://feeds.bbci.co.uk/news/technology/rss.xml"},
    {"name": "BBC Future / Science", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"},
    {"name": "The Guardian World", "url": "https://www.theguardian.com/world/rss"},
    {"name": "NPR News", "url": "https://feeds.npr.org/1001/rss.xml"},
]

# 2. 你的个人兴趣与英语水平（会注入给 Gemini 评分和改写）
USER_PROFILE = {
    "target_level": "B2（中高级，希望逐步过渡到 C1 原版阅读）",
    "interests": "科技趋势、商业洞察、心理学、全球社会议题、个人成长",
}

# 3. 评分维度与权重（AI 对每个维度打 1-10 分，Python 按权重算总分）
SCORING_DIMENSIONS = {
    "language_value": {
        "weight": 0.25,
        "desc": "语言学习价值：用词是否地道丰富，是否适合做精读与句式积累，而非纯短讯或电报体",
    },
    "utility": {
        "weight": 0.30,
        "desc": "实用性与信息密度：读完是否有长期认知增量或可迁移的视角",
    },
    "depth": {
        "weight": 0.25,
        "desc": "深度与思辨性：是否有分析、背景、观点碰撞，而非单纯的突发事件通报",
    },
    "relevance": {
        "weight": 0.20,
        "desc": f"与读者兴趣的匹配度（{USER_PROFILE['interests']}）",
    },
}

# 每次最多拉取多少篇未读候选参与评分（控制成本与速度）
MAX_CANDIDATES = 12