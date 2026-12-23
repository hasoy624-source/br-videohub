# BR VideoHub

面向短片制作的本地导演工作台。把剧本拆成分集和镜头，用第三方视频 API 或本机 ComfyUI 生成候选，再在同一项目里审片、对比和导出。

- **创作**：管理提示词、参考图和音视频素材，按模型选择画幅、时长、清晰度和线路。
- **任务**：排队、查看进度、处理失败任务；支持多个接口配置，不绑定单一服务商。
- **审片**：从视频库查看结果，对比候选片、截取画面，按项目和镜头整理成片。

## 快速开始 · Windows

准备 Python 3.9+（含 pip，用于引导安装）、Node.js 22.12+ 和 FFmpeg（`ffmpeg`、`ffprobe` 在 PATH 中）。安装时需要联网。项目本身使用 Python 3.12，脚本会通过 uv 准备独立环境。

```powershell
git clone https://github.com/hasoy624-source/br-videohub.git
cd br-videohub
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
.\start-demo.bat
```

也可以下载 ZIP，解压后在项目根目录打开 PowerShell，从安装命令开始执行。

| 模式 | 启动入口 | 本机地址 | 用途 |
| --- | --- | --- | --- |
| 演示 | `start-demo.bat` | http://127.0.0.1:8788 | 内置模型样例和模拟任务，无需密钥或 GPU |
| 正式 | `start.bat` | http://127.0.0.1:8787 | 使用自己的 API 或本机 ComfyUI |

两个模式的数据互相隔离。演示模式返回测试画面，不代表任何模型的实际画质或价格。

## 接入视频 API

在正式模式打开 **设置 → 算力 → 添加接口**，填写名称、服务商的 HTTPS 接口地址和 API Key。密钥只填在密钥框中。

- **模型目录自动同步**：适用于与内置目录协议兼容的服务。根据模型和线路信息列出可用档位。选择 1080P 时会匹配支持该档位的线路，不会把低分辨率结果强行放大。
- **自定义 · 异步 JSON**：适用于 POST 提交、GET 轮询的接口。按服务商文档填写模型 ID、请求体和响应字段，可选 Bearer 或 X-API-Key。保存只检查配置，不代表真实生成已成功。

例如，已填写模型 ID `video-fast, video-pro` 时，可以在现有 JSON 模板中设置以下字段，其他请求映射保持不变：

```json
{
  "model_options": {
    "video-fast": { "resolutions": ["720p"], "durations": [5, 10] },
    "video-pro": { "resolutions": ["720p", "1080p"], "durations": [5], "ratios": ["16:9", "9:16"] }
  }
}
```

![创作面板：按清晰度匹配线路，展示可选画幅和时长](docs/1080p.png)

上图为离线示例。真实参数、扣费和素材限制以服务商为准。首次验证建议只提交一条最短时长的任务，检查任务状态、成片和实际扣费。

## 本机生成与数据

仅使用视频 API 时无需安装 ComfyUI。若使用本地 H3 工作流，需自行准备兼容的 ComfyUI、节点和模型权重。可在首次启动前将环境变量 `H3WB_COMFY_ROOT` 指向包含 `python\python.exe` 和 `ComfyUI\` 的整合包根目录，或在设置中核对路径和地址。

默认仅监听本机。正式数据在 `data/`，演示数据在 `data-demo/`。Windows 下 API Key 使用当前系统账户的 DPAPI 加密。请勿提交数据目录、接口配置或日志。向第三方提交任务时，所选提示词和参考素材会发送至对应服务商。

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -m pytest -rs
cd web
npm run build
npm run dev
```

前端开发服务器默认代理到演示端口 8788；可通过 `H3WB_BACKEND` 指定其他后端地址。集成测试使用模拟服务，不需要付费 API Key。需要额外剧本目录的两项回归测试在没有对应样本时会跳过。
