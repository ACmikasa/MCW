# lsl_EEG：模块化脑电实时与离线检测

`lsl_EEG` 是一个独立运行的 EEG 子项目：实时模式通过 LSL 接收脑电流，离线模式上传历史文件并执行分析任务。

## 快速启动

在仓库根目录执行（Windows PowerShell）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r lsl_EEG\requirements.txt
cd lsl_EEG
..\.venv\Scripts\python.exe run_dev.py
```

浏览器打开：

- 登录页面：<http://127.0.0.1:8081/login>
- 首页仪表盘：<http://127.0.0.1:8081/>
- 实时监测：<http://127.0.0.1:8081/realtime>
- 离线检测：<http://127.0.0.1:8081/offline>
- 历史记录：<http://127.0.0.1:8081/history>
- 数据分析：<http://127.0.0.1:8081/analysis>
- 数据管理：<http://127.0.0.1:8081/data>
- 导航管理：<http://127.0.0.1:8081/navigation>
- 用户与权限管理：<http://127.0.0.1:8081/admin>
- 健康检查：<http://127.0.0.1:8081/health>

也可以直接从 `lsl_EEG` 目录启动自己的虚拟环境：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe lsl_backend.py
```

## 目录结构

```text
lsl_EEG/
├─ app/
│  ├─ main.py              FastAPI 应用、实时控制/SSE、页面路由
│  ├─ realtime_stream.py   SSE 协议编码
│  └─ config.py            运行配置
├─ api/
│  └─ offline_api.py       离线上传和任务查询接口
├─ acquisition/
│  └─ lsl_receiver.py      LSL 数据发现、连接、拉取和缓冲
├─ data/
│  ├─ schemas.py           EEGChunk、AnalysisResult 等统一数据结构
│  └─ loaders.py           CSV 文件读取，预留 EDF/BDF 入口
├─ models/
│  ├─ base.py              模型统一接口
│  └─ rule_based.py        当前使用的确定性基线模型
├─ services/
│  └─ offline_service.py   离线任务生命周期和模型调用
├─ web/
│  ├─ frontend.html         实时监测页面
│  └─ offline-detection.html 离线检测页面
├─ lsl_backend.py          兼容启动入口
├─ uploads/                临时上传目录，不提交 Git
├─ results/                结果目录，不提交 Git
├─ requirements.txt
├─ ARCHITECTURE.md         详细架构规划
└─ README.md
```

## 运行方式

正式入口是 `app/main.py`，推荐使用模块方式启动：

```powershell
python -m app.main --host 127.0.0.1 --port 8081
```

`lsl_backend.py` 是兼容入口，旧的启动习惯仍然有效：

```powershell
python lsl_backend.py --host 127.0.0.1 --port 8081
```

指定 LSL 流：

```powershell
python lsl_backend.py --stream-name MyEEG --stream-type EEG
```

也可以设置环境变量：

```text
LSL_STREAM_NAME=MyEEG
LSL_STREAM_TYPE=EEG
```

如果使用 `.env`，请复制 `.env.example` 为 `.env`，不要把 `.env` 提交到 Git。

## 用户与权限管理

首次启动会创建管理员：

```text
用户名：admin
密码：Admin@123456
```

请在首次登录后进入“用户管理 → 修改密码”立即更换密码。部署前也可以在 `.env` 中设置
`AUTH_ADMIN_USERNAME` 和 `AUTH_ADMIN_PASSWORD`；这两个值仅在认证 CSV 首次创建时生效。

系统预置角色：

- `admin`（系统管理员）：拥有全部权限。
- `operator`（操作员）：可以查看和控制实时采集，并执行离线分析。
- `viewer`（观察员）：只能查看实时监测。

管理员可以创建、编辑、停用、删除用户，重置用户密码，以及创建角色并组合以下权限：
`dashboard:view`、`realtime:view`、`realtime:control`、`offline:analyze`、`history:view`、
`analysis:run`、`data:view`、
`data:manage`、`navigation:manage`、`users:manage`、`roles:manage`。
密码使用 PBKDF2-SHA256 加盐保存，会话凭据使用 HttpOnly、SameSite Cookie。用户、角色、
角色权限、权限定义和会话分别保存在 `data/auth/` 下的 CSV 文件中，便于复制与迁移；该目录
已加入 `.gitignore`，不要将账号和密码哈希提交到版本库。可以通过 `AUTH_DATA_DIR` 指定其他目录。

## 实时数据流

```text
LSL 数据源
   ↓
acquisition/lsl_receiver.py
   ↓ 可选 db2 小波重构（保留 A11 与 D11 至 D5）
   ↓
app/main.py 的 /api/realtime/events（SSE 数据帧）
   ↓
web/frontend.html
```

`/ws` 只处理连接、开始、停止和状态等双向控制消息；`/api/realtime/events` 以 20 Hz 合并推送仅用于显示的最新 EEG 批次。浏览器落后时会跳过过期批次，不会无限回放积压数据。前端仍兼容 WebSocket `data` 消息，便于旧测试和渐进迁移。

`LSLReceiver` 负责接入、db2 去噪和缓冲，不负责疲劳评分、模型推理或页面逻辑。

实时监测页默认显示 C4、O1、O2、Oz，通道选项会匹配 LSL 提供的标签。可见通道均分绘图区，默认纵轴范围为 ±500 µV。
前端显示滤波默认开启 0.3 Hz 高通、60 Hz 低通与 50 Hz 陷波，频率和开关可单独调整。

“db2 小波去噪”开关默认关闭。启用后，后端直接重构 A4，等价于 A11 与 D11 至 D5 的总和。
500 Hz 采样时，按参考脚本的尺度换算标注约为 0–20.8 Hz。小波频带相互重叠，这个范围适合做对照实验，仍可能保留直流、低频漂移，或因强工频干扰产生混叠。
历史窗口达到 48 个采样点前，短启动数据会先原样通过。可在 `.env` 中设置
`EEG_DB2_DENOISE=true` 改为服务启动时默认开启，页面仍可随时切换。

## 测试

在 `lsl_EEG` 目录运行 Python 测试。浏览器测试需要 Node.js、Playwright 和 Microsoft Edge。

```powershell
python -m unittest discover -s tests
npm install --no-save --no-package-lock playwright
node tests/channel-resize-test.cjs
node tests/display-filter-test.cjs
node tests/waveform-render-test.cjs
```

## 离线检测接口

### 创建任务

```text
POST /api/offline/jobs
Content-Type: multipart/form-data
字段：file
可选查询参数：profile、window
```

返回：

```json
{"job_id":"abc123", "status":"queued"}
```

### 查询任务

```text
GET /api/offline/jobs/{job_id}
```

任务状态：

- `queued`：任务已创建
- `running`：正在读取和分析
- `completed`：可以读取 `result`
- `failed`：可以读取 `error`

当前支持：

- CSV：已实现基础数值读取
- EDF/BDF：接口已预留，当前会返回清晰的依赖提示

## 模型接入方式

当前使用 `models/rule_based.py` 作为基线模型，目的是先验证数据、接口和页面链路。以后接入 PyTorch、ONNX 或 scikit-learn 模型时，实现同一个接口即可：

```python
from data.schemas import AnalysisResult, EEGChunk

class MyModel:
    name = "my-model-v1"

    def predict(self, chunk: EEGChunk, metadata: dict | None = None) -> AnalysisResult:
        # 这里调用训练好的模型并返回统一结果
        ...
```

模型代码不要直接：

- 读取上传目录
- 操作 WebSocket
- 修改 HTML
- 拼接 API 响应

模型只接收标准化 EEG 数据，返回 `AnalysisResult`。实时和离线服务可以分别调用同一个模型适配器。

## 编辑规则

- `app/`：应用入口和路由组合
- `api/`：校验 HTTP/WebSocket 参数，不写算法
- `acquisition/`：硬件和 LSL 接入
- `data/`：文件读取和统一数据结构
- `processing/`：滤波、分段、特征计算（后续加入）
- `models/`：模型推理
- `services/`：业务流程和任务生命周期
- `web/`：前端页面结构与交互展示。当前 CSS 和 JavaScript 仍内嵌在页面中，后续可以在不改变 API 的前提下继续拆成 `web/assets/` 和 `web/js/`。

页面只展示后端返回的结果，不在浏览器里实现最终疲劳评分。

## 安全和版本控制

以下内容不应提交到 GitHub：

- `.env`
- EEG 原始文件
- 模型权重
- `uploads/` 中的上传文件
- `results/` 中的分析结果

这些路径已经写入 `lsl_EEG/.gitignore`。

## 后续开发顺序

1. 在 `data/loaders.py` 完善 CSV 的采样率、通道名和时间戳读取。
2. 添加 EDF/BDF 依赖和读取器。
3. 新建 `processing/preprocessing.py` 与 `processing/features.py`。
4. 用真实特征替换基线模型。
5. 让实时服务按窗口调用同一个模型接口。
6. 增加 `tests/`，覆盖文件读取、特征计算、模型输出和 API 状态。

详细边界和迁移建议见 [ARCHITECTURE.md](ARCHITECTURE.md)。
