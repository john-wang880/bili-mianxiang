# AGENTS.md：给接手的编码助手（Codex 等）

这是一个 **B站「一日一面相」视频全自动工作流**：
用户输入一个人物 → GPT 写面相文案 → 找真实画像 → 配音 → ffmpeg 合成竖屏视频 → 做封面 → 用 biliup 投稿到 B站。
当前分支供私有云端运行和本地离线验证。回复和界面文案都用中文。
先读 CLOUD.md。使用 Python 3.11+ 项目虚拟环境，执行 python cloud/run.py check 和 python cloud/run.py mock。
只有正式迁移后才可由私有定时任务调用 daily。禁止在环境构建、公开仓库 CI、测试和审阅任务里登录或投稿。
不要将私有状态目录、历史登录副本、密钥、刷新命令输出或工作台暴露在公网。以下 Windows 操作说明仅供旧版恢复。

---

## 1. 运行环境与常用命令

- 系统：Windows 11，PowerShell 7。项目根目录：`D:\bili-mianxiang`
- Python：`.venv\Scripts\python.exe`（3.13）。**始终用这个解释器**，不要用系统 python
- ffmpeg：用 `imageio-ffmpeg` 自带的，由 `facecast/utils.py::ffmpeg_exe()` 解析。系统里没装 ffmpeg/ffprobe
- 中文字体：`C:/Windows/Fonts/msyhbd.ttc`
- `scripts/*.ps1` 必须保存为 **UTF-8 带 BOM**，否则 Windows PowerShell 5.1 读中文会乱码或报错

```powershell
.\.venv\Scripts\python.exe main.py check                 # 环境自检（ffmpeg/字体/Key/biliup/登录/队列）
.\.venv\Scripts\python.exe main.py run --mock            # 离线跑通：不调 GPT、不调绘图、不投稿（安全）
.\.venv\Scripts\python.exe main.py run --person 苏轼 --no-upload   # 真实生成一期但不投稿（会花 API 费用）
.\.venv\Scripts\python.exe main.py models 6.3            # 列出 OpenAI 账号可用模型
.\.venv\Scripts\python.exe app.py --no-browser           # 启动工作台 + API（http://127.0.0.1:8765，/docs）
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. ⚠ 安全红线（必须遵守）

1. **原始归档里自动投稿开启，当前公开分支默认关闭**。显式投稿和私有 daily 入口仍会真实发布。检查只允许用隔离的 check、mock 或替身测试。
   测试一律用 `--mock` 或 `--no-upload`；调 API 测试时传 `"upload": false`。**未经用户明确同意不要投稿。**
2. 机密文件不打印、不提交、不外传：
   - `.env`（`OPENAI_API_KEY`）
   - `secrets/cookies.json`（B站登录凭证）
3. `biliup renew` / `login` 的输出里**含登录凭证**：不要把它们的输出写进日志或打印出来（见 `uploader.renew_login`）。
4. 不要替用户往 `.env` 填 API Key。用户自己用 `scripts/set_key.ps1` 从剪贴板写入。
5. `data/history.json` 记录已发布的期数和人物，删除或改坏会导致期数错乱、重复发布。

## 3. 目录结构

```
app.py                 软件启动器：启动 uvicorn、打开浏览器
start_app.bat          双击启动工作台（桌面快捷方式「一日一面相」指向它）
main.py                命令行：run / batch / upload / add / topics / models / make-character / check
run_daily.bat          工作流的 Windows 入口（python -m facecast.daily），无需 Codex 或工作台窗口
config.yaml            全部配置（模型、风格、画像、配音、视频、投稿）
.env                   机密（见上）；模板 .env.example
data/topics.txt        优先选题队列："人名" 或 "人名 | 本期角度"
data/history.json      每期记录：job_id/day/topic/status/bvid/path...
assets/people/         人物画像：人名.jpg（上传的或从维基自动下载的）+ 人名.json（来源/许可，用于署名）
assets/character.png   看板娘立绘（找不到真实画像时兜底）
assets/bgm/Sakuya.mp3   栏目固定配乐《Sakuya》（PeriTune），每期沿用，简介自动署名
output/<任务ID>_<人名>/ 每期产物：script.json audio/ portrait*.png render/ video.mp4 cover.jpg meta.json upload.log
tools/biliup/biliup.exe  B站投稿 CLI（biliup-rs v0.2.4）
secrets/cookies.json   B站登录凭证
examples/gpt_agent.py  用 GPT function calling 操控工作台 API 的示例
facecast/
  config.py      load_config()：DEFAULTS 与 config.yaml 深度合并；env() 读 OPENAI_* 变量
  llm.py         get_client(kind)：kind=None/IMAGE/TTS，可分别配 key/base_url；空 BASE_URL 时显式用官方地址
  research.py    写稿前联网查人物身份、生卒年与经历，保留来源；年份有争议时继续出稿
  script_gen.py  文案 prompt 与 generate_script()（JSON 输出、reasoning_effort、参数不兼容自动降级）
  real_image.py  维基百科 → Wikidata P18 → Commons：找真实画像、下载、写来源 json、生成署名
  portrait.py    analyze_image()（GPT 视觉定位本人脸 + 判断照片/绘画）、prepare_portrait()（人脸裁剪 + 1080 高清）、
                 ai_retouch()（images.edit 轻度修图）、generate_ai_portrait()（默认关闭）
  image_gen.py   绘图接口封装、看板娘生成/兜底、find_person_image()、cinematic 风格多图生成
  tts.py         edge-tts / OpenAI TTS / silent，逐句合成并拿到每句精确时长
  render.py      kepu 风格：黑底 + 居中画像 + 逐句字幕 PNG 叠加 + "AI生成"标识；cinematic 风格：多画面推拉
  cover.py       封面：画像脸部特写 + 底部白色粗描边大字人名（kepu）
  pipeline.py    produce()（生成一期，支持断点续跑和 progress 回调）、publish()（投稿，按已发数量重排期数）
  uploader.py    调 biliup.exe 投稿、投稿前 renew、清洗标签
  topics.py      人物队列读写、History（history.json）
  server.py      FastAPI：网页工作台 + REST API，单线程任务队列
  static/index.html  工作台前端（原生 JS，轮询 /api/episodes）
  mock.py        --mock 用的示例文案（曾国藩）
```

## 4. 核心流程（pipeline.produce）

1. **文案**：`generate_script(cfg, day, person, note)`
   - 模型 `gpt-6.3-astra`，`reasoning_effort: xhigh`
   - 输出 JSON：topic / title / cover_text / portrait_details / life_facts / portrait_prompt / desc / tags
   - `normalize_script()` 强制 `topic = 用户输入的人名`，完整语句用于配音，偏长的语句按标点分段；字幕按画幅折行
2. **画面**（`_pick_visual`，kepu 风格）：
   - 写稿时按人物身份选图，原图和署名保存在本期目录和 `script.json` 的 `portrait_source` 中。视频和封面沿用这份原图；正式日更遇到缺图时保留任务待重试。
   - `analyze_image()` 让 GPT 视觉返回本人脸框（多人古画能分清主角）和 photo/painting 判断；再用 Haar 在该框附近精修
   - `prepare_portrait()` 按脸框 ×2.35 裁正方形，放大到 1080 并锐化
   - **只有照片**才做 `ai_retouch()`。古画默认不修（`retouch_paintings: false`），因为实测 AI 会把古画修成矢量插画风
3. **配音**：edge-tts（`zh-CN-XiaoxiaoNeural`）逐句生成原始 MP3，转成 WAV 并补句间停顿。`tts.narration_tempo` 默认 1.10，姓名年份句及身份简介之后各留短顿。每次新渲染都从原录音做一次保音高变速，字幕和画面按各句成品 WAV 时长排列，随后混入原速《Sakuya》。单次试片用 `run --no-upload --narration-tempo 1.30` 覆盖默认值。
4. **视频**：`render_video_kepu()` 生成固定底图，逐屏 PNG 按累计帧号使用 ffconcat 叠加，混音后检查两条流
5. **封面 + meta.json**：简介末尾自动加"本视频由AI辅助创作。"和画像署名
6. **投稿**：`publish()` 按 `history.next_day()` 重新计算期数和标题（kepu 风格的期数只出现在标题里），然后调用 biliup

状态流转（history / API）：`generating → generated → uploaded | scheduled | upload_failed`，任务失败为 `failed`。
任务 ID 是纯 ASCII，如 `20261125-235058-b185`；目录名是 `任务ID_人名`。

## 5. API（server.py）

- 本机工作台、API 和视频预览均可直接访问。
- `POST /api/episodes {person, note?, upload?, publish_at?}`：`upload` 不传时按 `config.upload.enabled`
- 其他接口：`GET /api/episodes[/{id}]`、`POST /api/episodes/{id}/publish`、`GET|POST /api/queue`、
  `DELETE /api/queue/{name}`、`POST /api/queue/next`、`POST /api/portraits/{name}`、`GET /api/status`、`GET /api/health`
- OpenAPI 在 `/openapi.json`。如果要给 ChatGPT GPTs Actions 用，需要公网 https，并设置 `APP_PUBLIC_URL`（目前未做）

## 6. 文案规则（用户的明确要求，不要擅自改回）

- 片长以 165 秒为目标，优先 150～180 秒。若实测偏离，最多进行一次配音后的修订。资料不足不凑字，不改语速；肖像字数和配音占比仍须分别达 70%～80%。
- 写稿、审稿和配音后修订共用 `facecast/portrait_copy.py` 的肖像规则。写稿另读 `WRITING_GUIDE` 的改句示范，审稿另读 `REVIEW_GUIDE`。示例不可当作本期素材。开头判断后下一句就给出照片依据。固定画面不要求遮挡或缩放。古书给出看哪里、怎么比，照片给出这张脸的具体差别。每段接着回答同一个问题，避免用配饰、术语或同义复述拖时间。结尾从简短身份里的作品或行动转入生平。配音后改稿附上本期已审旁白，保留主线和自然接句，复核照片与书证。
- 每期围绕一个可当场验证的视觉反差。前置分析本期真实原图，用已校读书页帮助定位；写稿前参考最近十期已投稿的肖像要点。避开套用旧稿，原创看图部分与前十期连续重合 16 字、过度重复眼镜等道具时退改。相书和传记来源分别用 B/S 编号选择，程序还原本次目录中的书名和原始网址后再复核。自动选题参考近七日百科浏览量，自动选图比较同一编号的候选照片，优先清晰的单人近照，保留手动指定和已选图片。
- 主图固定，配音按整句合成。字幕根据语意和成品 WAV 静音调整，每屏通常 10～18 字、约 2～4 秒，至多两行；片头姓名年份完整同屏。书证段按口播插入最多两处核过的扫描局部，随后回到肖像。可用 kepu.show_book_pages 关闭。render/captions.json 记录逐屏时间、折行与原页代号。输出后完整解码核对音画时长。
- 首屏字幕保留姓名，年份用阿拉伯数字和半角连字符（如“约翰·卡马克，1970-今”“拉尔夫·贝尔，1922-2014”）。旁白按原句念姓名和年份，在世明确念“年至今”。随后一至两句简短身份介绍，独立核实出处。紧接着以“从面相上来看”原句进入肖像观察。具体年龄、事件和年份放后段。
- 连续讲清本图最有看头的 2～4 处。每处有看得清的位置、形状或明暗，以及能直接指认的画面依据。先给出这一张照片整体呈现的观感，用看得见的细节和有出处的书页解释，再用光线、角度或表情造成的反差加深判断，最后收回同一主题。表达参考：命理师佳琰《面相到底该怎么看？》 https://www.bilibili.com/video/BV1eD421u7fN/ 约 1:40 的局部观察和 3:45 的整体观感，取写作顺序。参照大都会博物馆摄影学员原文 https://www.metmuseum.org/perspectives/portraits 关于冷暖灯光与中性表情的对照。使用中性叙述，第一人称及第一人称引语须改写。可从局部带到整张肖像。有据段数、字数均应超过肖像部分的一半。每段须在实际旁白中交代已校读书页的概念，并回到本期照片；核查者同时看到照片及对应原页。三书版本、已核条目和缺口见 references/相书/校读说明.md。观察不用于推断性格、能力、健康、命运、经历，生平不倒证面相。
- 最后讲 2～3 件核实过的事或代表贡献，不再重复片头的姓名年份。每件绑定核查材料中的原始网址，图页和生平出处写入简介。配音、字幕和画面共用分段顺序。肖像占全篇字数及实测配音时长的 70%～80%，生平含年份占 20%～30%。字数忽略标点和空格。
- 先选定真实照片，再对照同图审稿。缺少照片、可靠资料或身份不能确认时，保留任务待重试。成片前按逐句 WAV 检查时长比例，超出范围回写具体比例并修订。每次生成至多做一轮配音后修改。完成的比例保存在 meta.json 的 narration_structure 中。
- 中文口语平实、连贯、直接，禁用免责、风险提示和方法自辩；保留画面和简介的 AI 标识、素材署名。人物别名与图片共用核过的身份，“达里奥”指桥水创始人 Ray Dalio。
- 每日北京时间 19:00 投稿。优先处理用户指定的人物，队列为空时主动联网搜索 AI、商业、游戏等领域的人物，核对身份、来源、真实照片并按人物去重。
- 图片必须是**真实**的画像/照片，不要用 AI 生成的人像（`ai_portrait: false`）；AI 只用于修图和裁剪
- 工作台「本期照片」默认自动配图，队列也可直接制作。手动选择 Commons 候选照片或上传本地图片时，选择仅用于本期，写稿、视频和封面共用选定的照片。

## 7. 已知的模型 / 接口事实

- 账号可用：`gpt-6.3-astra`（联网选题、资料核查、照片分析、写稿和审稿）、`gpt-image-2.6-sunburst`（修图）；`gpt-image-1` **不可用**
- `gpt-image-2.6-sunburst` 的 `images.edit` **不支持 `input_fidelity`**（代码会自动去掉并重试）
- openai SDK 版本 3.x（底层是 httpx2）。`.env` 里 `OPENAI_BASE_URL=` 为空字符串时，SDK 会读到空地址而报错，已在 `llm.py` 处理
- OpenCV 必须 `<5`：5.x 删除了 `CascadeClassifier` 和 Haar 模型
- biliup-rs 0.2.4：全局参数 `-u cookies.json`、`--proxy` 必须写在子命令**之前**；`--dtime` 要求在 4 小时之后；分区 `--tid 228` 已验证可用
- 维基百科从这台机器可以访问。请求要带 User-Agent（`real_image.UA`）

## 8. 旧版运行记录（迁移前，不能据此判断当前任务是否启用）

- 2026-11-29 核对：达里奥旧投稿 BV12wyUz3Ejs 已从创作中心移除，公开接口返回“稿件不可见”；曾国藩 BV1bqyUz7E8s 仍在已发布列表。两条原始成片在本地保留。

- ✅ 第 1 期「1.一日一面相：曾国藩」已投稿成功：BV1bqyUz7E8s（提交时在审核中）
- ✅ 刘备那期已生成（`output/20261125-235058-b185_刘备`），**未投稿**，下次发会自动编号为第 2 期
- ✅ 工作台 / API / GPT 示例都已跑通；桌面快捷方式已创建
- 2026-11-30 起由 Windows 每日任务 BiliMianxiangDaily 直接执行项目。北京时间 09:00 自动联网选人并制作，18:00 补做，19:00 提交。任务参数只有模块名。按日期保存本日制作结果与回执，重启可续做。
- ⏸ ChatGPT GPTs Actions 需要的公网映射未做
- 人物队列 `data/topics.txt` 目前是空的

## 9. 可以改进的方向（未做）

- 运行 python -m unittest discover -s tests。可以给 `normalize_script`、`wrap_text`、`prepare_portrait`、`History` 补 pytest

- 维基上同名人物的消歧义页目前直接放弃，可以结合 note 或让 GPT 选条目
- cinematic 风格在"人物 + 真实图片"改版后没有重新完整测试
- biliup 不支持自动加入合集
- 工作台目前只能看，不能直接改文案后再重新渲染

## 10. 修改代码后的自检

```powershell
.\.venv\Scripts\python.exe -c "import ast;[ast.parse(open(f,encoding='utf-8').read()) for f in ['app.py','main.py','facecast/server.py','facecast/pipeline.py']];print('ok')"
.\.venv\Scripts\python.exe main.py run --mock      # 必须能在约 1 分钟内出片，且不投稿
.\.venv\Scripts\python.exe main.py check
```
改完 `run --mock` 会在 `output/` 和 `history.json` 留下 status=generated 的测试记录：
删除对应的 `output` 目录，并从 `history.json` 里移除那条记录。这类记录不会影响期数编号。
