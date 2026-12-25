# 开始使用 InsightCut

InsightCut 在自己的电脑上运行。这里是介绍与文档网站；启动本地服务后，在浏览器打开工作台。

## 准备环境

- Python **3.11**、Node.js **22** 与 npm。
- 系统 PATH 中的 **FFmpeg** 和 **ffprobe**。PDF 文稿提取另需 Poppler 的 **pdftotext**。
- 用于生成文字、图片和配音的服务商账号与凭证。项目本身使用 MIT 许可证，模型调用可能产生服务商费用。

先验证工具可用：

```sh
node --version
ffmpeg -version
ffprobe -version
```

macOS 可使用 Homebrew 安装 FFmpeg 和 Poppler。Windows 可使用对应项目的安装包并将工具目录加入 PATH。更详细的依赖与测试说明见[贡献指南](../CONTRIBUTING.md)。

## 1. 获取源码

```sh
git clone https://github.com/SkyNotSilent/insightcut-jianying-image-video.git
cd insightcut-jianying-image-video
```

## 2. 配置后端

在项目根目录，macOS / Linux 运行：

```sh
cd ai-kepu-video-server
python3.11 -m venv venv311
source venv311/bin/activate
python -m pip install -r requirements-dev.lock --require-hashes
cp .env.example .env
```

Windows PowerShell 运行：

```powershell
cd ai-kepu-video-server
py -3.11 -m venv venv311
.\venv311\Scripts\python.exe -m pip install -r requirements-dev.lock --require-hashes
Copy-Item .env.example .env
```

新安装时复制配置示例即可。已有 `.env` 请继续使用，避免覆盖自己的设置。

## 3. 启动服务

在后端目录启动，仅监听本机：

macOS / Linux（已激活虚拟环境）：

```sh
python -m uvicorn api_server:app --host 127.0.0.1 --port 2002 --reload
```

Windows PowerShell：

```powershell
.\venv311\Scripts\python.exe -m uvicorn api_server:app --host 127.0.0.1 --port 2002 --reload
```

再开一个终端，从项目根目录运行：

```sh
cd ai-kepu-video-web/frontend
npm ci
npm run dev
```

打开 [本地工作台](http://localhost:2001)。后端健康检查位于 [localhost:2002/health](http://localhost:2002/health)。这两个地址只在你已启动本地服务时可用。

## 4. 连接模型服务商

打开工作台的“设置”。底部“保存配置”会保存全部设置，生文和生图也可单独保存。

### 生文连接

1. 选择智谱 GLM、OpenAI、Anthropic、Kimi、小米 MiMo、MiniMax 或 DeepSeek，也可搜索更多服务商。先确认站点，再填写 API Key。切换站点后需重新输入 Key。
2. 选择推荐模型，或在支持查询的渠道点击“拉取模型”。没有目录时可以手动填写模型 ID。历史模型仍会保留。“保存生文配置”只保存当前生文连接。
3. 转发服务可选择“OpenAI 兼容”或“Anthropic 兼容”，填写渠道给出的地址、Key 和原始模型 ID。OpenAI 地址通常以 `/v1` 结尾。Anthropic 地址填写到 `/v1/messages` 之前。

![生文设置示例，选择服务商和模型](screenshots/model-text.png)

[查看手机端服务商菜单](screenshots/model-phone.png)

### 生图连接

1. 点击“新增连接”，选择服务商并命名。支持 Agnes、OpenAI Images 及兼容接口、阿里云百炼 Qwen-Image、豆包 Seedream 和 Google Gemini。不同账号或模型可以各建一条连接。
2. 填好地址和 API Key 后可点击“拉取模型”，无需先保存。查询只读取目录，不生成图片。没有目录或查询失败时，可用内置推荐或手动填写模型 ID。用途不明的候选会单独分组，请确认支持生图。
3. 核对模型和尺寸，再点击“保存生图配置”。百炼地址中的 `{WorkspaceId}` 需换成自己的工作空间 ID。Seedream 使用已开通的模型或接入点 ID。Gemini 保留地址中的 `{model}` 占位符。Agnes 旧配置会自动识别。
4. 保存默认连接，或在创建项目、批次时单独选择。新项目保留当时的模型和尺寸。修改默认连接不会改变已有任务。可在“全片设置 → 图片模型”切换后续生图连接，已有素材保留。旧项目未指定连接时，每轮使用当时的默认连接。
5. “试生成一张”需先保存并确认，会发送一次示例请求，可能产生费用。保存和拉取目录都不会生成图片。更换服务商或地址后，需重新输入 Key 或明确清除原 Key。

![生图设置示例，查询渠道模型列表](screenshots/model-image.png)

示例列表随渠道和账号变化。

### 配音与声音克隆

启用豆包、MiMo 或两者，选择开放音色和配音参数。完成后可用底部“保存配置”一起保存。克隆声音需先确认授权，再上传参考录音并完成试听。

项目与素材保存在本机。生成所需文本或参考素材会发送给所选服务商。不要在 Issue、日志截图或代码中分享 API Key。

## 5. 完成第一条视频

输入主题，或粘贴完整文稿 → 生成预案 → 按需预览和编辑 → **确认并生成视频**。

确认后，图片、配音与 MP4 会在后台连续推进。预览和试听可选；剪映草稿只在请求导出时构建。失败时，先检查具体阶段的错误，已有素材继续保留。

批量预案支持同批 **2–50** 个主题或完整文稿，同时运行数 **1–10**；FFmpeg 视频渲染单独排队。参见[批量预案与成片流程](batch-video-workflow.md)。

## 6. 导出并继续剪辑

成片可以下载为 MP4，也可以在导出页请求剪映 / CapCut 草稿，选择自己习惯的本机目录。同名草稿默认另存副本；选择替换时保留备份。

剪映版本差异可能影响导入，请在客户端实际打开确认。项目与剪映、CapCut 无隶属或合作关系。备份与恢复说明见[内容保护与可靠性](reliability-remediation.md)。

## 遇到问题

- [公开问题反馈](https://github.com/SkyNotSilent/insightcut-jianying-image-video/issues)：附上复现步骤、系统版本和脱敏后的错误。
- [安全问题反馈](../SECURITY.md)：敏感内容走私密渠道。
- [参与贡献](../CONTRIBUTING.md)：Fork、分支、测试和 PR 的完整流程。
