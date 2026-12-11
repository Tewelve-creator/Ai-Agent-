from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> 项目根目录 aioffice-system/.env
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILE = _PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    app_name: str = "AI Agent Office Platform"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    frontend_origin: str = "http://localhost:5173"
    # 逗号分隔的管理员邮箱。未配置时无人具备管理员权限（不再 fail-open）。
    # 仅当 admin_dev_bypass=true 且 app_env=development|local 时，已登录用户可临时当管理员。
    admin_emails: str = ""
    admin_dev_bypass: bool = False
    # 体验角色仅允许在本地/开发环境显式开启；生产环境始终由管理员分配。
    allow_self_select_roles: bool = False

    # C-01：owner 票据签名密钥（HMAC）。生产务必在 .env 设置强随机值；
    # 未设置时使用 storage/.owner_ticket_secret 文件回退（开发态）。
    owner_ticket_secret: str = ""
    owner_ticket_ttl_seconds: int = 24 * 3600

    # C-03：凭据不放代码默认值；缺失时启动即失败（须通过 .env 注入强随机值）
    database_url: str = ""
    redis_url: str = ""

    minio_endpoint: str = "localhost:9100"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "ai-agent-files"
    minio_secure: bool = False

    llm_provider: str = "openai"
    llm_model: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    # 听写专用多模态模型（须支持 input_audio；留空则使用 LLM_MODEL）
    stt_llm_model: str = ""
    # PPT Agent 专用模型（仅大纲等 PPT 生成链路使用；未设 PPT_LLM_MODEL 时不走专用通道）
    ppt_llm_model: str = ""
    ppt_llm_api_key: str = ""
    ppt_llm_base_url: str = ""
    # 视频会议 AI 纪要专用（智谱等 OpenAI 兼容）；未配置则回落全局 LLM_*
    meeting_llm_model: str = ""
    meeting_llm_api_key: str = ""
    meeting_llm_base_url: str = ""
    # 文生图 / 图生图（火山方舟 Seedream）；Key/URL 空则回落 LLM_*
    image_gen_model: str = ""
    image_gen_api_key: str = ""
    image_gen_base_url: str = ""
    image_gen_size: str = "2K"
    embedding_model: str = ""
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    rag_embedding_backend: str = "local_model"  # local_model | api | local_hash
    rag_embedding_local_model: str = "intfloat/multilingual-e5-small"
    rag_embedding_cache_dir: str = "D:/AIModels/huggingface/hub"
    rag_embedding_device: str = "cpu"
    rag_embedding_batch_size: int = 16
    # RAG 入库限制与分块策略
    rag_max_upload_mb: int = 30
    rag_background_threshold_mb: int = 3
    rag_chunk_size: int = 700
    rag_chunk_overlap: int = 100
    rag_min_score_hybrid: float = 0.50
    rag_min_score_vector: float = 0.50
    rag_min_score_bm25: float = 0.25
    # 单次 LLM 请求上下文上限（字符），超限请求在发送前被拦截
    llm_max_context_chars: int = 200_000

    # ── AI 助手「首字」SLA（秒）───────────────────────────────
    # 目标：用户发送消息 → 界面出现第一个字 ≤ assistant_first_token_budget_seconds。
    # 关键路径上的前置步骤（意图识别、历史压缩、LLM 连接池）都按下述子预算优化，
    # 另在 SSE 层设置首字看门狗，超时立即推送可见文字，保证指标硬达标。
    assistant_first_token_budget_seconds: float = 5.0
    # 意图识别（流式 LLM）最长等待；超时降级 chat_tool，不阻塞回答
    assistant_intent_timeout_seconds: float = 2.5
    # 历史摘要（后台异步）单次最长执行时间
    assistant_compress_timeout_seconds: float = 8.0
    # 首字看门狗提前量：预留给 SSE 传输与浏览器渲染
    assistant_first_token_margin_seconds: float = 0.4
    # 首 token 延迟对冲：主请求超过该秒数仍无首个字时，并发发第二路取先到者。
    # 用于削平模型服务的长尾抖动；设 0 可关闭。
    llm_first_token_hedge_seconds: float = 1.2

    # 日历接口地址（张博洋模块），默认同源
    calendar_api_url: str = ""

    # 日程视频会议房间域名；公共实例禁止 iframe，前端用独立弹窗入会
    jitsi_domain: str = "meet.jit.si"

    # WebRTC TURN（可选）。未配置时仅用公共 STUN；建议 docker compose 起 coturn
    webrtc_turn_url: str = "turn:127.0.0.1:3478"
    webrtc_turn_username: str = "aioffice"
    webrtc_turn_credential: str = "aiofficeturn"
    webrtc_turn_external_ip: str = "127.0.0.1"

    # 跨模块内部调用基础地址（同一容器内即为本地 FastAPI）
    internal_api_base: str = "http://127.0.0.1:8000"

    # 浏览器 Agent：为 true 时优先 Playwright 抓取 JS 页面（需安装 playwright + chromium）
    browser_use_playwright: bool = False
    browser_playwright_executable_path: str = ""

    # QQ 邮箱 SMTP（旧邮箱登录；现已改为手机号短信）
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_ssl: bool = True
    # true=未配置短信服务时可回显验证码（仅开发调试）
    auth_demo_echo_code: bool = False

    # 兼容保留：旧腾讯云短信配置（已停用，可留空；当前使用下方阿里云短信）
    tencent_secret_id: str = ""
    tencent_secret_key: str = ""
    tencent_sms_sdk_app_id: str = ""
    tencent_sms_sign_name: str = ""
    tencent_sms_template_id: str = ""
    tencent_sms_region: str = "ap-guangzhou"
    # 模板变量按顺序填写，如 '["##code##"]' 或 '["##code##","##min##"]'
    tencent_sms_template_param: str = '["##code##"]'
    # 阿里云号码认证 · 短信认证（真实手机号验证码，当前使用中）
    aliyun_access_key_id: str = ""
    aliyun_access_key_secret: str = ""
    aliyun_sms_sign_name: str = ""
    aliyun_sms_template_code: str = ""
    aliyun_sms_template_param: str = '{"code":"##code##","min":"5"}'
    aliyun_sms_scheme_name: str = "默认方案"
    aliyun_sms_endpoint: str = "dypnsapi.aliyuncs.com"

    # 考勤
    attendance_require_biometric: bool = True
    # SFace 余弦阈值（真机默认 0.33；opencv_zoo 实验室推荐 0.363）；留空模型路径则用 backend/models 默认
    attendance_face_threshold: float = 0.33
    attendance_face_pixel_threshold: float = 0.55  # 兼容保留，不再参与判定
    sface_model_path: str = ""
    # 按人班次：false=目标须已在组织成员表；true=允许预入职手机号绑定
    attendance_shift_allow_prehire: bool = False
    # 按人班次：false=禁止生效日早于今天（防回填改规则）
    attendance_shift_allow_backdate: bool = False

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


class _SettingsProxy:
    """始终读取 get_settings()，便于热更新后生效。"""

    def __getattr__(self, item: str):
        return getattr(get_settings(), item)


# 兼容旧导入；业务代码请优先用 get_settings()。proxy 保证热更新后属性仍新鲜。
settings = _SettingsProxy()
