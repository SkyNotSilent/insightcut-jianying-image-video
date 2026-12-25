# InsightCut 项目说明

## 项目结构

```
Auto-jianji/
├── ai-kepu-video-server/    # 后端服务（FastAPI）
│   ├── api_server.py         # FastAPI 应用入口
│   ├── main.py               # 命令行工具入口
│   └── src/                  # 源代码
└── ai-kepu-video-web/        # 前端项目
    └── frontend/             # React 前端应用
```

## 启动服务

### 代理文档同步规则

- 本仓库同时维护 `CLAUDE.md` 和 `AGENTS.md` 两份代理说明。
- 两份文件的内容必须保持一致；如果修改端口、启动命令、环境变量、项目约定或开发注意事项，必须同步修改另一份文件。
- 默认端口固定为：前端 `2001`，后端 `2002`。前后端端口不能冲突。

### GitHub 发布与 PR 规则

- 代码、文档或配置的上线改动必须从 `codex/` 分支提交，推送分支后创建指向 `master` 的 Pull Request；禁止直接推送 `master`。用户说“推上线”或“发布”时，默认表示授权完成“分支 → PR → CI → 合并”流程，不表示授权绕过 PR。
- 提交前检查 `git config user.name` 和 `git config user.email`。邮箱必须是 GitHub 账号已验证邮箱或 GitHub `noreply` 邮箱；如果是 `.local` 或未绑定邮箱，先修正本仓库的提交身份，不得继续提交。
- PR 必须等待所有必需 CI 检查通过后才能合并。发布结果必须给出 PR 链接、合并提交 SHA、CI 结果和部署验证；单纯推送分支不得宣称已上线。

### 一键启动前后端

当用户说"启动"、"打开"、"重新启动端口"时，需要同时启动前后端服务：

**1. 停止旧进程（如果存在）**
```bash
# 停止前端（端口 2001）
lsof -ti:2001 | xargs kill -9 2>/dev/null || true

# 停止后端（端口 2002）
lsof -ti:2002 | xargs kill -9 2>/dev/null || true
```

**2. 启动后端服务**
```bash
cd ai-kepu-video-server && \
source venv311/bin/activate && \
python -m uvicorn api_server:app --host 127.0.0.1 --port 2002 --reload
```
- 后端地址：http://localhost:2002
- API 文档：http://localhost:2002/docs
- 健康检查：http://localhost:2002/health

**3. 启动前端服务**
```bash
cd ai-kepu-video-web/frontend && \
npm run dev
```
- 前端地址：http://localhost:2001

### 前后端配置对齐

- 前端配置文件：`ai-kepu-video-web/frontend/.env.development`
  ```
  VITE_API_BASE_URL=http://localhost:2002
  VITE_POLLING_INTERVAL=2000
  ```
- 后端监听端口：`2002`
- 前端开发端口：`2001`

## 重要说明

1. **后端入口文件**：使用 `api_server.py`（不是 `main.py`）
2. **虚拟环境**：后端需要激活 Python 3.11 的 venv311 虚拟环境；旧 venv 保留用于配套旧版本回退
3. **后台运行**：两个服务都应该在后台运行（`run_in_background: true`）
4. **启动顺序**：先启动后端，再启动前端（避免前端启动时后端未就绪）
5. **本机安全边界**：后端默认只监听 `127.0.0.1`；CORS 只允许 `http://localhost:2001` 和 `http://127.0.0.1:2001`，不得恢复任意跨域或局域网监听。
6. **批量预案**：Web 的“批量预案”支持每批 2–50 个主题或完整文稿（同批一种模式），并发默认 3、可选 1–10；创建只生成预案，明确确认后由持久化生产流程自动生成图片、配音和 MP4；预览和试听可选，剪映草稿仅按需导出。CLI 主题模式使用 `python main.py batch --file topics.txt --concurrency 1..10 [--no-wait]`，通过同一后端 API 执行。
7. **字幕与导出**：SRT/VTT、字幕资产和素材包必须复用 `SubtitleWriter`；导出必须经过 `AutoExporter` 的文件存在性与草稿预检，禁止用布尔值伪造成功。

## 开发注意事项

- 前端使用 React 19 + React Router 7 + Vite 8
- 后端使用 FastAPI + Python 3.11（本机替代环境 venv311，CI 同为 Python 3.11；不使用旧 Python 3.9 环境运行新版）
- 素材库按 `segment_index` 排序展示（播放顺序）
- 运行并发：普通/批量任务共用最多 10 个生成阶段；同一批预案和素材阶段共同遵守本批并发设置；导出最多 2 个、FFmpeg 渲染最多 1 个、试听最多 2 个，其他文件处理使用 4 个工作线程，状态读取使用独立的 2 个线程；导出状态和取消不等待文件队列。等待确认阶段释放生成名额；删除和关闭服务等待文件操作退出。
- 内容与导出：编辑按字段版本保存；重拆分有可恢复快照。同名剪映草稿默认另存副本，显式替换必须保留备份。用户选择任意本机草稿位置和登记合法外部媒体的能力必须保留。
- 数据迁移与恢复：SQLite 迁移前自动备份，导出记录持久化；具体接口、备份和环境回退见 `docs/reliability-remediation.md`。
- 本地维护巡检：在 `ai-kepu-video-server/` 下运行 `python scripts/maintenance_report.py --dry-run` 查看日志、数据库、媒体目录体量和未引用素材；只有显式使用 `--apply` 才会删除确认未引用的项目内部媒体文件；服务持有维护锁时拒绝删除，数据库异常停止，草稿内部、历史资产及克隆音色均受保护。不新增前端清理按钮、不自动删除。
- **任务失败不能丢已生成内容**：任何任务被标记为 `failed` 时，已经生成的分镜文本、图片 prompt、图片、音频、草稿文件等资产必须继续入库并在素材库/预览页正常展示；失败状态只表示后续流程停止，不代表清空或隐藏已有资产。
- **超时失败也要先保资产**：自动超时、手动失败、异常失败前，必须尽量保存当前已生成的 `task_segments` 和 `task_assets`，让用户能查看、替换、重新生成或基于已有素材继续处理。
- **后台任务巡检**：`TASK_SWEEPER_INTERVAL_SECONDS` 控制超时任务与孤儿 operation 的后台巡检间隔，默认 `300` 秒；等待确认和等待完成生产阶段不参与超时判定。

- **预案模板与输入**：模板目录供单项目/批量共用，当前设置互相独立，应用与创建均复制参数快照；主题目标字数 0 表示自动。完整文稿每卡/文件一篇，严格保留正文与空行；多文件提取最多同时 2 个。
- **成片流程恢复**：`production_flows` 保存明确确认的版本与目标；排队继续，服务重启中断的生成或渲染必须由用户重试，禁止静默重复服务商调用。新流程不要求先构建草稿，旧任务不自动推进。接口与验收见 `docs/batch-video-workflow.md`。

## 模型调用架构

### 生文模块（LLM）

使用 **LiteLLM** 统一调用层，支持 100+ 模型提供商：

- **服务商选择**：`llm.provider` 选择 LiteLLM provider 或项目扩展服务商；旧配置没有该字段时，先根据规范模型前缀、再根据 Registry 已识别的 `base_url` 推断，均无法识别则归入 `custom`。`protocol` 不参与 provider 推断，只在 `custom` 兼容路由中保留。
- **模型 ID**：已知服务商的模型保存为 LiteLLM 规范 ID（如 `deepseek/deepseek-chat`、`openai/mimo-v2.5-pro`），不使用 UI 显示名称作为运行参数。
- **自定义兼容接口**：`protocol` / `base_url` / `model` 仍可编辑，用于自定义 OpenAI-compatible 或 Anthropic-compatible 端点及旧配置兼容。
- **Provider Registry**：默认目录来自当前安装的 LiteLLM 本地元数据，并合并项目覆盖与 MiMo 等扩展；账号可用模型的在线同步是可选能力，失败不影响本地目录和已选模型。
- 服务商选择器优先展示智谱、OpenAI、Anthropic、Kimi、小米、MiniMax、DeepSeek 和两类自定义接口。官方推荐与站点见 `src/text/provider_catalog.py`。新建时用 `preset_base_url`，旧配置与历史 ID 继续沿用原值。自定义模型同步保留渠道原始 ID，运行时外层前缀仅用于选择 LiteLLM 协议。
- **凭证安全**：不得记录 API Key、Authorization header、provider secret 字段、完整凭证对象或模型同步请求数据。
- **核心文件**：`src/text/generator.py` 的 `_call_api()` 方法

### 生图模块

- 支持 Agnes、OpenAI Images 及兼容接口、阿里云百炼 Qwen-Image、豆包 Seedream 和 Google Gemini。模型与地址可以自定义。服务商目录、配置迁移和项目选择见 `src/image_connections.py`，请求与响应转换见 `src/media/image_protocols.py`，执行和重试见 `src/media/image_generator.py`。
- `image.connections` 为多连接列表，`image.default_connection_id` 指定默认连接。旧的 `api_url`、`api_key`、`model`、`size` 和 `SEEDREAM_*` 配置仍可读。Agnes 默认使用 `https://apihub.agnes-ai.com/v1/images/generations` 和 `agnes-image-2.1-flash`。
- 每条连接独立保存生图密钥。读取与保存响应只返回生图密钥是否已配置。留空保留原密钥，修改地址或服务商须重新输入或明确清除。禁止将生图密钥写入任务、模板、日志和错误信息，禁止自动切换账号重试。
- 新任务和批次创建时固定连接、模型、尺寸和地址指纹，模板仅引用连接 ID。旧项目未绑定时每轮使用当时的默认连接。工作台显式切换只影响后续生图。原连接被删除或更换地址时须重新选择，不影响已有素材和只补配音。
- 百炼使用带工作空间 ID 的 Images 兼容地址。Gemini 使用原生 `generateContent` 和 `x-goog-api-key`。保存配置不调用服务商，试生成须确认已保存的配置版本，仅发送一次生成请求。
- 生图目录通过 `POST /ai/native/video/kepu/config/image-models` 查询，见 `src/media/image_models.py`。未保存的 Key 可直接使用，复用本机密钥须匹配连接 ID、服务商、地址和配置版本。只读同源目录，不跟随重定向，不试生成。无法确认类型时分组显示，始终保留手填入口。
- Agnes 的 `response_format` 必须放在 `extra_body.response_format`。默认 `IMAGE_CONCURRENCY` 为 8，Agnes 同一 Key 在滚动 60 秒内最多发出 20 个请求，429 优先按 `Retry-After` 等待，缺省为 60 秒。
- **统一重试策略**：`GENERATION_RETRY_COUNT` 控制额外重试次数（0–5，默认 2），`GENERATION_RETRY_INTERVAL_SECONDS` 控制普通失败的基础等待秒数（1–60，默认 5）并按尝试次数递增；HTTP 429 仍优先遵循服务商 `Retry-After`

### TTS 模块

独立配置，`tts.enabled_providers` 控制豆包与 MiMo 是否同时开放，`tts.provider` 只表示新任务的默认 provider。任务创建和重配音接口统一使用带 provider 的 `voice_type`：

- **豆包 TTS**：`provider=doubao`，支持 `auth_method=access_token` 的 `api_url/appid/token/cluster/default_voice` 旧版配置，也支持 `auth_method=api_key` 的 `api_url/api_key/cluster/default_voice` 火山 API Key 配置；音色列表来自本地 SQLite。
- **统一音色 ID**：预置音色使用 `mimo:<voice_id>` 或 `doubao:<voice_id>`，MiMo 本地克隆音色使用 `mimo-clone:<clone_id>`；旧的不带前缀 ID 仍兼容。
- **小米 MiMo TTS**：配置保存在 `tts.mimo.base_url/api_key/model/clone_model/default_voice/format/style_prompt/speed_level`。
- **小米接口注意**：MiMo TTS 不走 `/v1/audio/speech`，而是请求 OpenAI 兼容的 `/v1/chat/completions`；待合成文本放在 assistant message，风格指令放在 user message，音频从 `choices[0].message.audio.data` 读取 base64 后写出 wav。
- **小米预置音色**：`mimo_default/冰糖/茉莉/苏打/白桦/Mia/Chloe/Milo/Dean`；`/ai/native/video/kepu/voices` 可按 `provider/include_disabled` 返回双端预置音色与 MiMo 本地克隆音色。
- **音色列表**：SQLite 内置 MiMo 9 个与豆包 10 个预置音色；设置页可分 provider 全选、半选或关闭，所有已开放音色都可试听。豆包默认开放当前账号已授权的“爽快思思”与“讲解小明”，默认为讲解小明。
- **TTS 参数**：任务和分段会快照 `speed_level`（很慢/偏慢/正常/偏快/很快）；豆包额外保存 `volume_ratio`，MiMo 额外保存 `style_prompt`，设置改动不会悄悄改掉旧任务。
- **MiMo VoiceClone**：克隆模型固定为 `mimo-v2.5-tts-voiceclone`。上传的 MP3/WAV 或浏览器录音会统一转换为 24 kHz 单声道 WAV，保存到 `data/media/_voice_clones/<clone_id>/reference.wav`，试听保存为同目录 `preview.wav`。
- **VoiceClone 安全与限制**：必须确认声音授权；参考音频转为 Base64 后不得超过 10 MB。小米没有远端保存 `voice_id` 机制，每次克隆合成都从本地临时组装 `data:audio/wav;base64,...` 作为 `audio.voice`；DataURL 不得写入数据库、配置或日志。
- **VoiceClone 生命周期**：状态为 `draft/ready/failed/hidden`；只有试听成功的克隆音色才能启用。已被任务引用的克隆音色删除时只做隐藏，未引用的才删除本地文件。克隆失败也必须保留参考音频和已生成试听。

## 存储配置

### 本地存储模式（当前使用）

**只使用本地存储**，所有文件存储在本地：

- **媒体文件目录**：
  - `output/` - 新任务生成的文件（如"开心"项目）
  - `data/media/` - 旧任务的文件（如"3:4测试v3"）

- **媒体服务端点**：`/media/{file_path}`
  - 自动支持两个目录，优先查找 `output/`，回退到 `data/media/`
  - 示例：`http://localhost:2002/media/开心/images/segment_000.png`

- **上传/生成文件**：
  - 统一使用 `LocalUploader` 复制到 `data/media/`
  - 不再支持 OSS/COS 上传、`USE_REMOTE_DB` 切换、MySQL/Redis 远程模式
  - 数据固定使用本地 SQLite：`ai-kepu-video-server/data/local.db`

## 贡献验证

- 开发/CI 安装后端 requirements-dev.lock（含哈希），更新锁使用 uv pip compile requirements-dev.txt --python-version 3.11 --universal --generate-hashes --output-file requirements-dev.lock。
- 日常前后端端口仍为 2001/2002；隔离全栈测试默认 2101/2102，浏览器测试 2103，不复用开发服务。
- 运行 ruff check src api_server.py、npm run lint、scripts/check_contribution.py；完整产物验证运行 scripts/verify_local_flow.py。

### 项目网站

- GitHub Pages 是公开产品介绍与文档站，工作台仍在本机 2001/2002 运行。沿用 `docs/assets/` 品牌素材；案例来自 `docs/showcase/`，禁止把本机运行数据复制到站点。
- `python scripts/build_site.py` 仅发布 Git 登记的文档与静态资产，构建到 `site-dist/`；`python scripts/check_site.py` 检查全部本地链接。
- 在前端目录运行 `npx playwright test --config=playwright.site.config.js` 验证 390/768/1440 宽度、真实视频播放与文档，预览服务使用独立端口 2104。

- Pages 发布使用 `.github/workflows/pages.yml`，只接收本仓库 `master` 的成功 push CI；发布前校验 8 项检查、最新 SHA 和构建产物身份，不执行 PR 产物中的代码。失败、PR、过期运行不能部署。配置与回退见 `docs/pages-release.md`。
