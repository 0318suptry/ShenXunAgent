# 深寻 · ShenXun Agent

**一个能在 Windows 上真正干活的桌面 AI Agent：本地 GGUF（llama.cpp / Ollama）推理、工具调用循环、每一步都看得见、断网也能聊。**
**A Windows desktop AI agent that actually does the work: local GGUF (llama.cpp / Ollama) inference, a real tool-calling loop, every step visible, works offline.**

[![Release](https://img.shields.io/badge/release-1.0.4-4D6BFE)](https://github.com/0318suptry/ShenXunAgent/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0A1120)](https://github.com/0318suptry/ShenXunAgent/releases/latest)
[![Python](https://img.shields.io/badge/PySide6-Qt6-3ED598)](https://www.qt.io/qt-for-python)
[![Local](https://img.shields.io/badge/inference-local%20GGUF-FFC857)](#)
[![Offline](https://img.shields.io/badge/offline-yes-8EA3C8)](#)

> **关键词 / Keywords**：`desktop agent` · `AI agent` · `llama.cpp` · `Ollama` · `GGUF` · `local LLM` · `offline AI assistant`
> · `tool calling` · `DeepSeek` · `Qwen` · `PySide6` · `Windows desktop app` · `本地大模型` · `桌面智能体` · `工具调用` · `联网搜索` · `Vulkan` · `硬件加速`

**下载即用，不用装 Python**：[Releases](https://github.com/0318suptry/ShenXunAgent/releases/latest) 里两个文件——
`ShenXunSetup-1.0.4.exe`（安装版，约 185MB）或 `ShenXunAgent-1.0.4-portable.zip`（免安装，解压双击即开）。
安装包内置 Python 3.13 运行时、llama.cpp 全套运行库（CPU + Vulkan 后端）、VC 运行库，拷到 U 盘也能跑。

**它能干什么**（这些都是实装的，不是路线图）：

| 能力 | 说明 |
|---|---|
| 本地推理 | 选一个 `.gguf` 就能离线聊，llama-server 自动起停；也支持 OpenRouter / 任意 OpenAI 兼容接口 |
| 工具调用 | smolagents 工具循环：读写文件、跑 Python、列目录、联网搜索，最多 N 步，可中断 |
| 看得见 | 思考过程可折叠、工具卡片显示参数与返回值、逐字吐字、tok/s 统计 |
| 联网搜索 | 360 / 百度 / Bing 三引擎带评分融合，抓正文再答，**搜完能点开看它到底读了哪些网页** |
| 硬件加速 | Vulkan 后端，设置里可切 自动 / 强制 GPU / 强制 CPU，GPU 起不来自动退回 CPU |
| 思考强度 | 输入栏直接切 关 / 低 / 中 / 高，普通对话与 Agent 都生效 |
| 本地服务扫描 | 扫本机 11434 / 1234 / 8080 / 18080 等端口，直接给出别的客户端要填的 Base URL + Key + 模型名 |

![主界面：工作 Agent 调用工具、聊天流里看得见每一步](docs/screens/main.png)

![设置页：本地 GGUF 参数与硬件加速检测](docs/screens/gpu.png)

![联网搜索详情：每条结果的标题、链接、摘要与正文节选](docs/screens/search.png)

---

## 最新一版：硬件加速 · 看得见搜索结果 · 输入栏思考强度（1.0.4）

三件事都做成了能点、能看、能测的东西，不是"占位开关"。

**1）硬件加速（真 GPU）**

- 程序目录的 `Ollama必要启动库\` 里现在多了 `ggml-vulkan.dll`（45MB，llama.cpp build 12814 的 Vulkan 后端）。
  llama.cpp 运行时按同目录里的 `ggml-*.dll` 自动加载后端，所以这个 dll 到位 = GPU 通道打通。
- 设置 → 模型与 API → 本地 GGUF 新增 **「硬件加速」** 下拉（自动 / 强制 GPU / 强制纯 CPU）+ **「检测显卡」** 按钮：
  读注册表拿显卡名、检查 Vulkan 后端库、直接告诉你"自动模式会怎么选"。
- 启动逻辑（`app/server.py`）：选 GPU 时先按 `-ngl 99`（全部层卸载）启动，**失败自动退回 CPU 再战一次**，
  并给出带日志的错误，不会出现"开了加速整台机器都起不来"。
- 实测（本机 Intel UHD 730 核显 + 3B Q4_K_M，`_test_gpu.py` / `_test_cpu.py`）：

| 后端 | 加载耗时 | prompt 速度 | 生成速度 |
|---|---|---|---|
| Vulkan GPU | 8.6s | 21.5 tok/s | 6.5 tok/s |
| 纯 CPU | 6.5s | 72.2 tok/s | 13.0 tok/s |

  结论：**核显和 CPU 抢内存带宽，反而慢一倍**。所以"自动"模式只在检测到 NVIDIA / AMD / Arc 这类独显时才开 GPU，
  只有核显就走 CPU 并在界面上写明原因；想自己试就切「强制 GPU」。

**2）看得见它搜了什么**

联网搜索完的那一行不再是纯文字摘要，下面多了 **「🔍 查看搜到的 N 条结果」**：
点开是深色弹窗，逐条列出标题、可点的原始链接、搜索摘要，再往下是真正抓到的正文节选（哪几篇、抓了多少字一眼看清）。
链接用系统浏览器打开，点过就知道模型是照着哪段话回答的。

**3）思考强度搬到输入栏**

输入栏加号、麦克风旁边多了一个 **「🧠 思考：关 / 低 / 中 / 高」** 下拉，随手切、立刻存进 `config.json`，
下一句就生效；普通对话和工作 Agent 两条链路都认这个值（`app/agent.py` 也补了 `thinking` / `effort`）。
设置页里那个「深度思考」开关仍然有效，两边同步。

---

## 上一版：设置窗口比例修复（1.0.3）

之前五个设置页是**直接塞进 Tab** 的，内容一长就把窗口的最小高度顶上去，1080p / 高缩放下
底部「保存并应用」直接掉到屏幕外。

改法：

1. 每页都套一层 `QScrollArea`（`widgetResizable=True`、无边框、竖向滚动条 9px 细条），内容再长也只在自己页内滚；
2. 窗口尺寸按屏幕可用区自动收：目标 `980×760`，但最多 `屏宽-60 / 屏高-90`，最小 `820×560`，并允许最大化、带缩放手柄；
3. 底部按钮条留在布局外层（不随页面滚动），所以任何尺寸下都钉在窗口底部。

实测（离屏渲染 + 几何计算，`_test_settings_fit.py`）：

| 窗口 | 保存按钮位置 | 是否在窗口内 | 需要滚动的页 |
|---|---|---|---|
| 980×760 | y=728..747（高 760） | 是 | 模型与 API |
| 840×620 | y=588..607（高 620） | 是 | 模型与 API / 功能开关 / 人设卡片 |
| 840×560 | y=528..547（高 560） | 是 | 对话模式 / 模型与 API / 功能开关 / 人设卡片 |

---

## 上一版：本地已跑起来的模型，一键拿到 URL / Key（2026-11-28 第四次更新）

场景：模型已经在自己电脑上跑着（Ollama、LM Studio、llama.cpp、vLLM……），但换到别的客户端
（DeepSeek Harness、Cherry Studio 之类）要手填地址和 Key，很容易填错格式。

现在「⚙ 设置 → 模型与 API」页顶部多了一块 **「本地模型已在跑？扫一下就有 URL 和 Key」**：

1. 打开设置自动扫一遍（也可以点「扫描本机服务」重扫），只探本机端口，不发外网请求；
2. 候选端口：`11434`(Ollama) / `1234`(LM Studio) / `8080`(llama.cpp) / `18080`(深寻自己起的) /
   `8000`(vLLM·SGLang) / `8001`(LocalAI) / `5001`(KoboldCpp) / `7860`(oobabooga) / `9997`(Xinference)；
3. 每个端口先打 `/v1/models`，401 就标「需要填真实 Key」，拿不到再退回 Ollama 原生 `/api/tags`；
4. 列表里每行显示 `服务名 · http://127.0.0.1:端口/v1 · N 个模型 · Key: 建议值`；
   **双击某行**或点「用这个」→ Base URL / Key / 文本模型一起填好，并自动拉一次模型列表校验；
5. 「复制 URL + Key + 模型」把这三行整理成可直接粘到别的客户端的文本；「复制格式说明」复制下面那段写给人的格式说明：

```
Base URL : http://127.0.0.1:端口/v1        ← 必须以 /v1 结尾
API Key  : 多数本地服务不校验，随便填非空（Ollama 填 ollama、LM Studio 填 lm-studio）
模型 ID  : 用扫描结果里的名字原样填（如 llama3.2:3b）
```

实测（本机，`app/localscan.py` + `_test_localscan.py`）：

- 起了个假 OpenAI 服务在 `12345` → `probe()` 返回 `http://127.0.0.1:12345/v1`、模型 `['llama3.2:3b', 'qwen2.5-7b-instruct']`；
- 真机扫描同时命中两个在跑的 llama-server：
  `http://127.0.0.1:8080/v1` → `E:\模型\qwen2.5-3b-instruct-q4_k_m.gguf`，
  `http://127.0.0.1:18080/v1` → `E:\模型\DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf`。

---

## 上一版：深度思考可开关 + 真联网搜索（2026-11-28 第三次更新）

这次只加能力，不改原有的用法。两个开关都在「⚙ 设置 → 功能开关」页，改完保存立刻生效。

### 1. 深度思考：开 / 关 / 强度

| 后端 | 开思考时发的参数 |
|---|---|
| OpenRouter | `reasoning: {"enabled": true, "effort": "low/medium/high"}` |
| DashScope（通义）/ 硅基流动 / 本地 vLLM | `enable_thinking: true` |
| deepseek-reasoner、o1/o3 这类 | 本身就在思考，参数不用加，只影响“显不显示” |
| 关掉时 | 不发参数，并把 `reasoning_content` 增量**直接丢弃**，聊天流不会冒出思考区，能省一截输出 token |

思考区还是原来那块可折叠的「💭」，逐字吐字也照旧。

### 2. 联网搜索：像 DeepSeek 客户端那样先搜再答

国内网络里单一引擎不可靠，所以做成了**三引擎轮询 + 相关性打分**：

1. 中文查询：360 → 百度（新鲜请求 + 退避重试）→ Bing RSS 兜底；英文查询：Bing RSS → 360 → 百度；
2. 每个引擎的结果按“查询词覆盖率”打分（中文用二字滑窗切词），明显跑偏的整份丢掉——这一步是必须的，实测 Bing 中文站会把「我的世界 基岩版」退化成「我（汉语汉字）」，不打分就会把垃圾喂给模型；
3. 取分最高的一份，**跟跳转链到最终地址**（百度的 `link?url=` 也能还原），再抽 1～5 篇正文（剥脚本样式、按 `apparent_encoding` 修编码）；
4. 拼成带 `[1][2]` 编号的资料塞进 system prompt，要求模型引用编号并在末尾列「来源」；聊天流里会先出现一行 `🌐 联网搜索「…」：5 条结果，已读 3 篇正文`；
5. 结果缓存 10 分钟，同一问题不会反复打搜索引擎。

不需要任何搜索 API Key。普通对话模式是“问前自动搜”；工作 Agent 模式里模型可以自己调 `web_search` 工具（同一个实现）。

实测（`app/websearch.py`）：
- 「宁夏 贺兰县 天气 预警」→ 贺兰天气预报 ×4 家不同域名（去重后不再全是同一站）；
- 「我的世界 基岩版 1.21 更新内容」→ B 站/什么值得买相关条目，正文抓到 1605 / 1270 字；
- 「二次根式 分母有理化 例题」→ 人人文库/道客巴巴的练习题文档。



工具栏现在只有四项：`模式下拉` · `⚙ 设置` · `启动本地推理` · `清空对话`。

### 1. 两种模式，随时切

| 模式 | 行为 | 适合 |
|---|---|---|
| **工作 Agent** | 交给 smolagents：先列步骤再动手，能读文件、写文件、跑 Python、联网搜 | 让它干活 |
| **普通对话** | 不走 Agent 引擎，直接走 `/v1/chat/completions` 流式接口，只用知识和人设聊天，**不碰任何文件、不执行任何工具** | 闲聊、答疑、省 token |

模式下拉就在工具栏；切换会立刻生效，并写进 `config.json` 的 `mode` 字段（`agent` / `chat`）。

### 2. 一个设置窗口管全部（`app/settings.py`）

| 页 | 内容 |
|---|---|
| 对话模式 | Agent 总开关、显示执行步骤、显示工具卡片、**逐字吐字**、速度统计、二次流式开关、吐字速度、保存会话、启动动画、最大步数、温度、单次最大字数、工作目录 |
| 模型与 API | 后端切换（本地 GGUF / 云端 API）、GGUF 路径、上下文 / 线程 / GPU 层数 / 端口 / llama-server 路径；云端 base_url + key + 文本 / 图像 / 语音模型，三个「拉取」按钮直接读 `/v1/models` |
| 功能开关 | 长期记忆、项目栏、截图提问、语音转写，以及「打开记忆目录 / 打开配置目录」 |
| 人设卡片 | 角色名、对你的称呼、头像字、**人设正文可直接编辑**，可载入内置默认卡 / 从 txt 导入 / 导出 txt / 预览拼好的系统提示词 |
| 运行环境 | 内置 Python 路径、11 个常用库检查（绿=已装 红=缺）、一键补全、额外装包、清华镜像 |

人设卡存两份：`聊天记录及记忆/人设卡片.json`（桌面布局）或 `persona.json`（普通目录），并同步进 `config.json` 的 `persona` 段。
改角色名 / 称呼时，内置卡里的「深寻」「遐蝶」会被自动替换，模型不会叫错人。

### 3. 逐字吐字：这次是真做到了

之前“看不到一字一句”有两个根因，第二个才是致命的：

1. **模型太快**：实测 nemotron 免费池把整段答复在 0.17 秒内推完（15 个 delta 挤在同一瞬间），界面上第一帧就已经是全文；
2. **结束时被一把倒空**：流一结束就调 `finish()`，而 `finish()` 会把缓冲区里没吐完的字直接 `flush()` 到底——所以哪怕中途有逐字，等你真正去看时也早就是全文了。

现在的做法是「缓冲区 + 按字/秒匀速放出 + 说完了也要吐完」：

1. 模型给多少字都先进队列（`AssistantMessage._pend_body / _pend_reason`），思考区和正文两条队列互不抢占；
2. 定时器不是“每帧吐 N 个”，而是按**每秒多少字**累加（`_acc` + 单调时钟），攒够一个字才吐，速度调到 5～200 字/秒都能精确执行，不会掉字；
3. **上游说完了只标记 `_finishing`，不 flush**：剩下的字继续按速度吐，吐空才真正收尾（光标 `▍` 也是这时才消失）——这是这次真正的修复点；
4. 收尾防止干等：还剩一大坨时按“总量 / 4.5 秒”定速，长篇不会让你看半分钟；
5. 标点有呼吸感：`。！？` 停 50ms、`，、；：` 停 25ms（加速状态自动减半）；
6. 点一下气泡＝立刻看全文（`mousePressEvent` 里直接 `flush`），不想等动画时有出口；
7. 设置里关掉「逐字吐字」就退回整块渲染；边打字边显示真实速度（多少字 / 每秒多少字）。

实测（离屏跑真实 `App` 实例，144 字、上游 0.2 秒砸完）：首字 0.13s，到 50 字 1.33s，3.74s 吐完，每 100ms 只多 5～8 字——是真的一字一句。

普通对话模式本身还是一条真 SSE 流，所以它是“网络 token + 本地匀速放出”双保险。

另外去掉了默认的「最终答复二次流式」——它为了顺滑会多打一次 API，反而让“半天不回”更明显；现在默认关闭，需要时在设置里打开。

另外去掉了默认的「最终答复二次流式」——它为了顺滑会多打一次 API，反而让“半天不回”更明显；现在默认关闭，需要时在设置里打开。

---

## 一、Agent 引擎选型（2026-11-28 更新）

### 0. 最终用的引擎

| 项目 | 内容 |
|---|---|
| 引擎 | **smolagents 1.26.0**（HuggingFace 官方开源 Agent 框架，Apache-2.0） |
| 接入位置 | `app/engine_smol.py`（`ToolCallingAgent` + `OpenAIServerModel` + `BridgeTool` 包装现有工具） |
| 负责什么 | 工具调用、步数上限、参数校验、工具结果回填、错误重试、最终答案提交 |
| 我们只提供 | 模型地址（本地 llama-server / 云端 OpenAI 兼容）、工具（`app/tools.py`）、事件回调（token/工具卡片/步骤） |

### 0.1 为什么不是 Hermes Agent

你上传的 `hermes-agent-main`（Nous Research，MIT）是完整产品级框架，我也实际装了依赖、跑到 `run_agent.AIAgent` 构造阶段，但它有两条硬门槛：

1. **强制 ≥64K 上下文**：`ValueError: Model ... has a context window of 4,096 tokens, which is below the minimum 64,000 required by Hermes Agent.` 本机 7B Q4 在 CPU 上开 64K KV cache 内存吃不消，本地模式直接不可用；
2. **依赖全部按 `python_version >= '3.14'` 门控**（openai/pydantic/fastapi/uvicorn/pywinpty/winrt 等），它是给自己那套 3.14 运行时 + PM + gateway 设计的，塞进 3.13 单文件壳需要替换整条运行时，不是“套壳”能解决的。

所以只保留它的思路（工具循环交给成熟框架），实际换成同为大厂官方、轻量可打包的 smolagents。

### 1. 早期壳子的参考项目

| 项目 | 内容 |
|---|---|
| 仓库 | https://github.com/Maximilian-Winter/llama-cpp-agent |
| 许可证 | MIT |
| 定位 | 给本地 LLM 做结构化函数调用的轻量框架（早期 `app/agent.py` 的循环骨架参考它） |


### 2. 它的 Agent 循环和工具调用怎么实现的

核心在 `src/llama_cpp_agent/function_calling_agent.py` 的 `FunctionCallingAgent.generate_response()`，骨架很短：

1. 把用户消息加入对话历史；
2. 调 `intern_get_response()` → `LlamaCppAgent.get_chat_response()`，生成时挂上 `LlmStructuredOutputSettings`（由 Pydantic 工具模型自动生成的 GBNF 语法），所以模型只能吐出「函数名 + 参数」的合法 JSON，不会跑格式；
3. 如果返回的是字符串 → 说明模型给了最终答复，结束循环；
4. 如果返回的是函数调用列表 → 逐个执行（`tool_registry` 按名字找到 Pydantic 模型，实例化后调 `.run()`），把结果拼成一段 `Function Calling Results: ...` 文本，以 `tool` 角色塞回对话；
5. 再问一次模型，重复 2–4；
6. 终止条件有两个：模型直接输出文本，或者模型调用了内置的 `send_message` 工具（这个工具会把内容推给 UI 回调，然后 break）。

工具注册就是把 Pydantic `BaseModel` 子类包成 `LlamaCppFunctionTool`，字段的 `Field(description=...)` 直接变成给模型看的参数说明。它还自带 `read_text_file` / `write_text_file` 这类基础文件工具。

### 3. 为什么选它

- **循环足够“素”**：没有 LangChain 那套抽象，200 行以内就能读明白，改起来不会牵一发动全身；你要求“保留稳定底层、只做必要修改”，这种小骨架最合适。
- **本来就是为本地小模型设计的**：自带 GBNF 约束、`k_last_messages` 历史裁剪、`send_message` 终止约定，这些在云端 Chat API 项目里通常没有。
- **MIT**：商用、改、闭源分发都没问题。
- **纯 Python**：和你要求的技术栈一致，打包成 exe 不需要 Node/Electron。

没选另外几个的原因：
- `AtomicBot-ai/atomic-agent`（MIT，3597★）：TypeScript/Electron，功能很全，但改人设和界面等于重写一个前端，且体积大。
- `rongxinzy/RongxinAI`（AGPL-3.0）：有桌面端 + GGUF，但 AGPL 对“可商用/闭源分发”不友好。
- `llama.cpp`（MIT）：是推理引擎，不是 Agent；它被我当作**底层引擎**保留（见下）。
- `Sentdex/minion`（MIT，单文件 coding agent）：很轻，但定位是终端 coding，没有 GUI，也不做多轮人设。

### 4. 在它基础上改了哪些地方

| 原项目 | 改造后 | 为什么 |
|---|---|---|
| `llama-cpp-python` 进程内推理 | `llama-server.exe` 子进程 + OpenAI `/v1/chat/completions` | llama-cpp-python 在 Windows 上要本地编译（或等不稳定的预编译轮子），PyInstaller 单文件打包极容易缺 DLL；llama-server 是官方预编译二进制，稳、可换 GPU 版本、还能开 `--jinja` |
| GBNF 语法强制 JSON 函数调用 | OpenAI `tools` + `tool_calls` 协议（并保留文本 JSON 兜底解析） | 云端 API 和 llama-server 都原生支持同一套协议，一套循环吃两种后端；GBNF 只对本地有效，且不同模型模板差异大 |
| `FunctionCallingAgent` 类 | `app/agent.py` 的 `Agent` 类（同样的 while 循环、工具结果回填、文本即终止） | 去掉对 llama-cpp-python 的硬依赖，事件改成回调，方便 GUI 显示每一步 |
| 自带的 `read/write_text_file` 两个工具 | 5 个工具：`web_search` / `list_files` / `read_file` / `write_file` / `run_python`，全部限制在工作目录内 | 满足你要求的工具集；加路径越界检查，避免模型乱改系统文件 |
| `system_prompt` 参数 | `app/persona.py` 注入深寻人设全文 + 行为规则 + 工具协议 | 人设一字不删 |
| `k_last_messages_from_chat_history` 按条数裁剪 | 按上下文字符预算裁剪 + 会话落盘 | 本地上下文小，按条数裁容易一刀切掉关键信息 |
| 无 UI（控制台回调） | `app/ui.py`：PySide6 聊天式界面 + 流式渲染 | 你要的图形界面；做成聊天软件的样子：气泡、头像、思考过程折叠、token 逐字出现、工具调用卡片 |

> 说明：GUI 用的是 **PySide6（Qt6）**，不是 Tkinter。原因很实际——Tkinter 依赖 Tcl/Tk 数据文件，在精简 Python 环境下连窗口都建不起来，打包更容易踩坑；Qt 的 wheel 自带全部运行库，单文件打包稳定，样式也能精确控到 #4D6BFE。

---

## 二、项目目录结构

```
ShenXunAgent/
├─ main.py                  # 入口，只负责把 app 拉起来
├─ app/
│  ├─ __init__.py
│  ├─ config.py             # config.json / .env / 会话读写
│  ├─ persona.py            # 深寻人设全文 + 行为规则 + 工具协议
│  ├─ llm.py                # OpenAI 兼容流式客户端（SSE、思考字段、工具增量）
│  ├─ server.py             # llama-server 子进程管理（--jinja、探活、停止）
│  ├─ tools.py              # 5 个内置工具 + 工作目录沙箱
│  ├─ agent.py              # Agent 循环（改造自 llama-cpp-agent，流式版）
│  └─ ui.py                 # 聊天式界面：气泡 + 思考折叠 + 逐字输出 + 工具卡片
├─ llama/                   # 把 llama.cpp 的 Windows 版解压到这里（llama-server.exe）
├─ requirements.txt
├─ .env.example             # 云端 API 的可选配置
├─ build.bat                # 一键装依赖 + 打包
└─ README.md                # 本文档
```

运行时会在 exe 同目录生成（如果你把 exe 放在只读目录，会自动改存 `%APPDATA%\ShenXunAgent`）：

- `config.json`：模型路径、上下文、线程、端口、云端 key、工作目录
- `session.json`：上次的对话历史
- `llama_server.log`：llama-server 的输出日志（启动失败时先看它）

---

## 三、依赖清单

| 依赖 | 版本 | 用途 |
|---|---|---|
| `requests` | 2.34.2 | 调本地 `/v1` 接口、云端 API、抓搜索页；没有它连不上模型 |
| `PySide6-Essentials` | 6.9.2 | Qt6 界面库，窗口/控件/样式全在里面 |
| `pyinstaller` | 6.22.3 | 只有打包时用，运行时不参与 |

`llama-server.exe` 不是 pip 依赖，是 llama.cpp 官方 Release 里的预编译程序，放到 `llama\` 目录即可。

---

## 四、配置说明

### 1. GGUF 模型怎么选

- 格式认 `.gguf`，量化优先 **Q4_K_M**（体积和质量的平衡点）。
- 你这台 16G 内存 + i5-12400 + 核显，建议：
  - 想稳 + 中文好：Qwen2.5-7B-Instruct-Q4_K_M（约 4.4GB）
  - 想要工具调用最听话：Hermes-2-Pro-Mistral-7B-Q4_K_M（约 4.1GB）
  - 内存紧张 / 要同时开虚拟机：Qwen2.5-3B-Instruct-Q4_K_M（约 2GB）
- 模型文件放哪都行，程序里「选择模型」会记住路径，没有写死。

### 2. llama.cpp 怎么放

去 llama.cpp 的 GitHub Releases 下载 **Windows x64 预编译包**（CPU 版或 Vulkan 版都行），解压后把整个文件夹里的 `llama-server.exe`（以及同目录的 DLL）放到：

```
ShenXunAgent\llama\
```

也可以在「本地设置 → llama-server」里直接指定 exe 路径，或者放进系统 PATH。

### 3. 本地推理参数

| 参数 | 默认 | 说明 |
|---|---|---|
| 上下文长度 `-c` | 4096 | 越大越吃内存；本地小模型别贪大，4096–8192 够用 |
| CPU 线程 `-t` | 6 | i5-12400 是 6 核 12 线程，填 6 |
| GPU 层数 `-ngl` | 0 | 核显建议先 0；有独显可以拉到 99 试试 |
| 端口 | 18080 | 被占用会自动换一个 |
| `--jinja` | 强制开启 | 不开就没有聊天模板和工具调用，这一条不能省 |

启动命令实际是这样（程序自动拼）：

```
llama-server.exe -m 你的模型.gguf --host 127.0.0.1 --port 18080 -c 4096 -t 6 -ngl 0 --jinja
```

### 4. 可选云端 API

两种方式，二选一：

1. 界面里点「云端设置」，填 Base URL / API Key，点「拉取模型」从 `/v1/models` 读列表；
2. 复制 `.env.example` 为 `.env`，填：

```
OPENAI_BASE_URL=https://api.deepseek.com/v1
OPENAI_API_KEY=你的key
OPENAI_MODEL=deepseek-chat
```

「拉取模型」的规则：

- 默认勾选「只看免费模型」。判断依据是 OpenRouter 那套 `pricing` 字段（prompt / completion 都是 0 才算免费），拉下来会自动排在前面并只显示免费的；
- 服务端不返回价格信息时（DeepSeek 官方、大多数本地兼容服务），无法判断免费与否，会列出全部并在状态行说明；
- 列表可编辑，拉不到想要的名字就手动敲。

**图像模型**：同一个 Base URL / Key 下再填一个图像模型名（比如 `gpt-image-1` 或其它 OpenAI 兼容的生图模型），Agent 就多了一个 `generate_image` 工具。它走 `/v1/images/generations`，把图存到工作目录 `images\` 里，并在聊天流的工具卡片里直接显示缩略图。不填图像模型也不影响文字对话，只是这个工具会返回提示让你先配置。

`.env` 只是兜底，`config.json` 里填过的值优先。云端只在你主动切换后端时才会用到，本地模式完全不发外部请求（除了你让它搜索、生图）。

---

## 五、界面说明

就是聊天软件的样子：

- **遐蝶**的消息靠右、蓝色气泡；**深寻**的消息靠左，带「深」字圆头像和名字；操作类提示（第几步、切换模型）居中灰字。
- **思考过程**：两条通道都认——模型返回 `reasoning_content`（DeepSeek、部分 Qwen 在 `--jinja` 下走这个字段），或者正文里用 `...` 包起来（DeepSeek-R1-Distill 系列就是这种），都会被拆进独立思考区，不会混在回答里。正文一开始输出，思考区自动收起，点「已思考（点击展开）」能翻回去看。
- **逐字输出**：正文是流式的，一个 token 一个 token 往外冒，末尾有 `▍` 光标，生成完自动去掉。
- **工具调用**：以卡片形式插在对话流里——调了什么工具、参数、真实返回；返回太长只显示前 6 行，点「展开返回内容」看全部。
- 输入框 `Ctrl+Enter` 发送，`Enter` 换行；窗口底部状态栏显示后端、模型、当前在做什么。

## 六、本地运行步骤

```bat
cd /d D:\工作区\Doubao\chats\2026-11-27\ShenXunAgent

python -m pip install -r requirements.txt

python main.py
```

进去之后：

1. 点「选择模型」挑 `.gguf`；
2. 点「启动本地推理」，等状态变成「就绪」（首次加载几十秒）；
3. 在左下输入框里说人话，`Ctrl+Enter` 发送；
4. 工具调用会以卡片插进对话流：调了什么、参数、真实返回（长的可展开）。

---

## 七、打包成单文件 exe

```bat
cd /d D:\工作区\Doubao\chats\2026-11-27\ShenXunAgent

python -m PyInstaller --noconfirm --onefile --windowed --clean ^
  --name ShenXunAgent ^
  --icon assets\icon.ico ^
  --add-data "assets;assets" ^
  --exclude-module tkinter ^
  --exclude-module unittest ^
  main.py
```

产物：`dist\ShenXunAgent.exe`（约 60–90MB，Qt 运行库全在里面）。

图标说明：`assets\icon.png` 是原始图（鲸尾 + `<>` 徽章），`assets\icon.ico` 由 Pillow 从它生成多尺寸（16/24/32/48/64/128/256）。

- `--icon` 决定 exe 在资源管理器、桌面、任务栏里显示的图标；
- `--add-data "assets;assets"` 把图标打进包内，程序运行时从 `_MEIPASS\assets\icon.ico` 读出来，用于窗口左上角和任务栏图标；
- 换图标只需替换 `assets\icon.png`，再跑一次生成 ico 的那行 Pillow 代码，然后重新打包。

**内置运行库不进 exe**：`runtime\`（约 190MB，自带 Python 3.13 + numpy/pandas/matplotlib/openpyxl/python-docx/bs4/lxml/pypdf/requests/Pillow/pyperclip + pip）放在 exe 同级目录。编译时把整个 runtime 塞进单文件 exe 的话，每次冷启动都要解压 190MB，会慢到不能忍，所以按 llama-server 的老规矩，跟着 exe 一起发。

注意事项：

1. **必须在 Windows 上打包**，交叉打包不行。
2. `--windowed` 去掉黑框控制台；调试阶段可以先不用它，这样报错能看见。
3. onefile 每次启动要先解压到临时目录，**冷启动 3–6 秒**是正常的，不是卡死。
4. 杀毒软件可能对“单文件 + 自解压”敏感，误报就加白名单；别用奇怪的名字。
5. `llama-server.exe` **没有**打进 exe：它是独立进程，还有 CPU/Vulkan/CUDA 不同版本，塞进去只会让包变成几百 MB 且换不了后端。发布时把 `llama\` 文件夹和 exe 放一起。
6. 打包后不要删 `build\`、`ShenXunAgent.spec` 以外的源码，改代码重新打包时直接复用 spec 更快。
7. 如果要把 exe 发给别人：`ShenXunAgent.exe` + `llama\` + 自己的 gguf（模型太大就别带了，让对方自己选）。

---

## 八、打包后 exe 使用说明

1. 双击 `ShenXunAgent.exe`，首次启动会在同目录生成 `config.json`。
2. 第一次用：选模型 → 启动本地推理 → 聊天。
3. 想换模型：随时点「选择模型」，换完重新「停止推理 / 启动本地推理」。
4. 想让它处理文件：点「工作目录」，选一个文件夹（比如 `D:\工作区`），之后它读写文件都被限制在这个目录里。
5. 工具卡片是给你查账用的：模型说要做什么、实际调了什么、工具真实返回了什么，全在对话里；它要是吹牛，你一眼能看出来。
6. 关掉窗口 = 停掉 llama-server 子进程 + 保存这次对话；下次打开会接着上次的上下文。
7. 想清空记忆：点「清空对话」。
8. 输入栏左边「＋」：截图提问（把窗口藏起来抓全屏）/ 上传图片 / 上传音频转文字。图片会作为多模态内容发给当前文本模型，所以后端必须是云端、模型要能看图。
9. 「🎤」：点一下开始录音，再点一下结束，自动转文字填进输入框（走云端 `/v1/audio/transcriptions`，用的是「语音模型」那一栏）。
10. 「运行环境」：看内置 runtime 在哪、11 个常用库哪些缺，「一键补全运行库」按清华镜像补齐，也能自己填包名装。

---

## 十、启动动画 / 加载进度 / 吐字速度 / 内置运行库

- **人设默认关闭**：系统提示词只用中性《工作规则 + 工具协议》（约 880 字），模型不知道「深寻」是谁，按标准桌面助手干活。想要角色扮演就点工具栏「人设：关」切成「人设：深寻」，配置项 `use_persona`，下一条消息生效。开着人设时提示词约 3075 字，本地小模型会多耗 token，这就是默认关掉的原因。- 启动和加载模型时弹同一个开屏：白鲸从右上角游进深海徽标的逐帧动画（用户视频按 12fps 抽成 61 帧 jpg，放在 `assets\whale\`，**只取画面、不带背景音乐**），下面一行 `⏱ 正在唤醒深寻… 0:03` 计时 + 进度条 + 百分比。
- llama-server 本身**不吐加载进度**，所以进度条按启动耗时渐近估算（最多 90%），服务真正就绪才跳 100% 并关闭——是估算，不是假装的实时。
- 每条回复气泡底部有一行速度：生成中实时刷新 `⚡ 128 字 · 4.2s · ≈30.5 字/s`，结束后冻结成 `⚡ 共 128 字 · 4.2s · ≈30.5 字/s`。现在按**实际吐出的字数**统计，比 token 计数更贴近你看到的观感。
- 吐字速度单位是**字/秒**（设置里 5～200，默认 40）；旧版配置里的 1～12（字/16ms）会自动换算迁移过来，不会一升级就变成每秒 1 个字。
- 内置运行库：`runtime\` 自带 Python 3.13（36MB 基础 + 第三方库），`run_python` 优先用它，不依赖系统 Python。
- 库清单：numpy、pandas、matplotlib、openpyxl、python-docx、beautifulsoup4、lxml、pyperclip、pypdf、requests、pillow，外加 pip 以便「一键补全」。
- `runtime\` 要跟 exe 放一起；删了它程序照样能开，只是 `run_python` 会退回系统 Python。
- 换开屏动画：把视频抽帧覆盖 `assets\whale\f_*.jpg`，再重新打包即可（帧数、尺寸不限，程序按文件名顺序播）。

---

## 九、已知边界（没做的部分，按约束不擅自加）

- 思考过程能不能单独显示，取决于模型：云端 DeepSeek 会给 `reasoning_content`，本地 Qwen3 之类在支持时也会给；如果模型把思考直接写在正文里，那就只能跟着正文一起流出来，程序不会硬拆。
- 点「中断」不会立刻掐断当前这一句生成：流式请求没法安全半路取消，它会把当前这句吐完再停，然后不再进入下一步。
- 没有 RAG / 向量库：你没要求。多模态只做了「提问带图」（图片随这一轮发给能看图的云端模型，历史里只留文字占位），不支持生成图之外的图像编辑。
- `run_python` 优先跑**内置 runtime**（`runtime\python.exe`，带 numpy/pandas 等 11 个常用库），找不到才退回系统 Python；两条路都跑不了时会给明确错误，不会假装跑过。
- 本地小模型的工具调用能力参差不齐：它可能把调用写成一段 JSON 文本，`agent.py` 里做了兜底解析；如果还是不行，换 Hermes 系列或把 temperature 调低。
