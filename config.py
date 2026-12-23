"""
可調整的設定集中在這裡；改完重啟服務即生效。
密鑰（token、密碼、連線字串）不放這裡，一律放 .env。
"""

# --- AI ---
AI_MODEL = "claude-haiku-5-5"      # 換模型後要用真實 API 實測
# LINE reply token 約 1 分鐘失效：萃取(8×2) + 回答(20×2) = 最長約 56 秒
AI_TIMEOUT_SECONDS = 20
KEYWORD_TIMEOUT_SECONDS = 8

# --- 防濫用（每 24 小時）---
DAILY_MESSAGE_LIMIT = 30           # 每人上限
GLOBAL_DAILY_LIMIT = 300           # 全體上限
MAX_REQUEST_BYTES = 1024 * 1024    # 單次請求大小上限（LINE webhook 只有文字，1 MB 很寬裕）

# --- 排程（台灣時間）---
CRAWL_INTERVAL_HOURS = 3
CLEANUP_HOUR = 4
BROADCAST_HOUR = 9
# 09:00 剛好在重啟時，中午前重啟完成就補推；太晚則不打擾用戶，等隔天
BROADCAST_CATCHUP_UNTIL_HOUR = 12
BROADCAST_ARTICLE_COUNT = 5        # 一則推播裡放幾篇（LINE 卡片上限 12）
BROADCAST_CANDIDATE_COUNT = 15     # 先取幾篇候選，再由 AI 挑主題不重複的

# --- 資料保存 ---
CONVERSATION_RETENTION_DAYS = 30   # 隱私說明會自動引用這個數字
DB_SIZE_LIMIT_MB = 400             # Supabase 免費 500 MB，達 80% 就刪最舊文章
TRIM_PERCENT = 20

# --- 新聞來源：某媒體失效時在這裡增減（名稱, RSS 網址）---
TAIWAN_FEEDS = [
    ("中央社", "https://feeds.feedburner.com/rsscna/social"),
    ("自由時報", "https://news.ltn.com.tw/rss/society.xml"),
    ("ETtoday", "https://feeds.feedburner.com/ettoday/news"),
]
