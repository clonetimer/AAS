# P1-C R1 低 Token 机理规划器（首批实现）
目标：维护人员自然语言机理→可核查关系→人工确认→现有 P0 冻结→autogen 正常模型与机理残差→DOR/FEC 校准。不是通用代理，不允许模型执行代码、读取文件/数据库、控制设备、决定阈值或补造物理参数。
## 技术选型
- JSON Schema structured outputs + 独立语义准入（JSONSchemaBench, Geng et al. 2025, https://arxiv.org/abs/2501.10868）；合法 JSON 不代表机理正确。
- LLM-Modulo（Kambhampati et al. ICML 2024, https://proceedings.mlr.press/v235/kambhampati24a.html）：模型建议，确定性约束与工程人员共同验证。
- LLMLingua-2（Pan et al. ACL Findings 2024, https://aclanthology.org/2024.findings-acl.57/）：公开压缩效果不能外推到机理；先删除无关上下文，不损失否定/单位/条件。Lost in the Middle (Liu et al. TACL 2024, https://aclanthology.org/2024.tacl-1.9/) 支持控制上下文范围。
- https://github.com/ollama/ollama/blob/main/docs/capabilities/structured-outputs.mdx 与 https://developers.openai.com/api/docs/guides/structured-outputs：统一紧凑 schema，Ollama format/OpenAI strict response_format。https://developers.openai.com/api/docs/guides/prompt-caching：稳定前缀、缓存计费由服务商控制，不填充无意义 tokens。
## 首批实现
只发送人工选定的最多24个可观测参量名/单位、设备、目标、工况列名和完整机理分句。编号C/S复用原文，无遥测行、标签列名、预览、留出、文件路径、历史对话。输出关系最多3条、追问3条、640输出token上限、无自动重试。确定性检查引用、参量、单位和 scope；保守条件/滞后提示。只支持两种已有 autogen 关系，一次人工确认一条；未确认/不支持的关系不能执行。不可凭引用保证物理真实性。正常/机动等条件只适用部分工况的关系不能自动推广到全工况；需要分工况准备数据或后续扩展。问题用原文编号定位，用户补充到机理文本再规划，不回传历史聊天。相同版本/模型身份/输入/提示/schema短时内存缓存15min，命中零新生成；改动使旧确认无效。模型标识、输入及提示哈希、原文证据、usage与人工确认绑定冻结方案。缓存和待确认凭据重启后失效；已冻结不变。实际 API token 使用量缺失显示未知，不猜测。 
## 配置
默认关闭，手动模式始终可用。管理员设置 AAS_PLANNER_PROVIDER=ollama、AAS_PLANNER_MODEL=<本地已下载的准确标签>、可选 AAS_PLANNER_PORT=11434；Ollama 必须由管理员配置本机服务并关闭其云功能（OLLAMA_NO_CLOUD=1），不会自动下载。运行前从本机 /api/tags 核对精确模型和摘要，只连接 127.0.0.1，无代理/重定向；这不能证明第三方 daemon 本身绝对不外联。云模式固定 OpenAI 官方 HTTPS Chat Completions，AAS_PLANNER_PROVIDER=openai、AAS_PLANNER_MODEL=<支持strict JSON Schema的模型>、AAS_PLANNER_ALLOW_CLOUD=1、OPENAI_API_KEY 环境变量，同时每次UI明确许可发送文本/列名/单位。无自动云回退或API凭据入库。云数据留存由服务商实际策略决定，store=false非零留存承诺。生产涉密资料需单位授权。本地 LLM 运行时/权重未随便携版分发。 
## 下一步
领域知识 RAG（经授权资料、版本、精确段落、短检索）、多关系/动态/工况限定 DSL、分级模型路由与 DOR 机理证据/补测建议仍需实现。禁止用真实飞行数据做未授权云实验。质量评价须独立冻结中文案例，记录结构通过、语义映射/条件/遗漏、拒答、安全、token、延迟、实际成本与人工确认成本；不能以缓存命中或格式正确替代理解准确率。
