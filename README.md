# 一日一面相 · B站全自动工作流

**迁移说明**　[私有云端运行、离线自检与恢复](CLOUD.md) · [完整公开归档](https://github.com/john-wang880/bili-mianxiang/releases/tag/archive-20261213) · [素材来源](CREDITS.md)

当前分支默认关闭自动投稿。公开仓库不含登录信息或定时运行实例。历史归档保留了旧配置，里面的自动投稿开关是打开的。以下工作台操作针对原 Windows 版本。

**每天一个人**：优先采用你指定的人物，空队列时自动搜索 AI、商业、游戏等领域人物。程序自动完成 **GPT 写稿 → 真实画像 → AI 配音 → 合成视频 → 生成封面 → 投稿 B站**。

## 软件用法（推荐）

双击桌面上的 **「一日一面相」**（或项目里的 `start_app.bat`），浏览器会打开工作台：
输入人物 →（可选）角度 / 画像 → **开始制作** → 2~5 分钟后出片，勾了"做完直接投稿"就自动发到 B站。
关闭黑色窗口即退出。

同一个程序也是 **API**，GPT 可以操控它：
- 接口文档：`http://127.0.0.1:8765/docs`，OpenAPI：`/openapi.json`
- 本机工作台和 API 打开即用。
- 主要接口：`create_episode`（输入人物开始制作）、`get_episode`（进度/文案/日志）、`publish_episode`（投稿/定时）、
  `list_episodes`、`get_queue` / `add_to_queue`、`upload_portrait`、`get_status`
- **用自己的 GPT（function calling）操控**：先开工作台，再运行 `.\.venv\Scripts\python.exe examples\gpt_agent.py`，
  直接说"做一期刘备，讲他的大耳朵，做完发出去"
- **ChatGPT 的 GPTs → Actions**：远程接入时，在 HTTPS 网关配置身份验证并转发到本机服务，再将网关的 OpenAPI 地址导入 Actions。

## 视频风格

默认仿照 B站「一日一科普」：
- 标题 `N.一日一面相：人名`
- 竖屏使用**真实画像/照片**，配百科式旁白和字幕。片长以 165 秒为目标，优先 150～180 秒。若实测偏离，最多进行一次配音后的修订。资料不足不凑字，不改语速；肖像字数和配音占比仍须分别达 70%～80%。
- 每期围绕一个可当场验证的视觉反差。前置分析本期真实原图，用已校读书页帮助定位；写稿前参考最近十期已投稿的肖像要点。避开套用旧稿，原创看图部分与前十期连续重合 16 字、过度重复眼镜等道具时退改。自动选题参考近七日百科浏览量，自动选图比较同一编号的候选照片，优先清晰的单人近照，保留手动指定和已选图片。
- 主图固定，配音按整句合成。字幕根据语意和成品 WAV 静音调整，每屏通常 10～18 字、约 2～4 秒，至多两行；片头姓名年份完整同屏。书证段按口播插入最多两处核过的扫描局部，随后回到肖像。可用 kepu.show_book_pages 关闭。render/captions.json 记录逐屏时间、折行与原页代号。输出后完整解码核对音画时长。
- 画像：你上传的优先，否则自动从**维基百科 / 维基共享资源**找（多为公有领域古画、老照片，来源和许可自动写进简介）
  → GPT 视觉定位本人的脸（多人古画也能分清主角）→ 头肩特写裁剪 → 照片用 `gpt-image-2.6-sunburst` 轻度修图（去噪、修复、提清晰度，五官不变；古画不修以保留画风）→ 1080 高清
- 都找不到时用看板娘（`make-character` 生成）
- 开场在照片上显示姓名与年份，在世字幕写“1970-今”这样的格式，已故写“1922-2014”这样的格式。首句旁白照常念姓名与年份，在世明确念“年至今”。随后用一至两句交代已核身份，紧接着以“从面相上来看”给出整张照片的观感，再用书页、细节及光线或角度的反差解释。先用全篇的 70%～80% 讲清照片上最值得看的 2～4 处；多数段以实读相书概念组织，同段对照照片，简介列图页；最后讲 2～3 件有出处的生平事实；这一段连同开场身份句占 20%～30%。简介附来源。字数和实际配音时长分别核对，字幕跟随同一组句子。
- 旁白与字幕用中性叙述，第一人称引语改为间接转述。写稿使用已核书证，审稿对照原图和原书扫描页。检索表见 [相书校读说明](references/相书/校读说明.md)。人物的经历和贡献由独立资料核实。
- 旁白、字幕、标题、封面和简介都直接讲人物，结尾落在具体行动或作品上；生成后逐句检查防御性文稿。
- 封面 = 画像的脸部特写 + 底部白色粗描边大字人名

## 每日晚七点投稿和优先选题

每天北京时间 19:00 投稿一期。Windows 任务 BiliMianxiangDaily 直接运行本项目。北京时间 09:00 联网选人和备片，18:00 补做，19:00 向 B 站提交。任务沿用当前 Windows 用户运行，电脑须开机、已登录并联网。要指定选题，可以在工作台或 `data/topics.txt` 中加人，一行一个。

```text
曾国藩 | 结合《冰鉴》讲他的识人之道
刘备 | 史书记载的"垂手过膝、顾自见其耳"
苏轼
```
`|` 后面是可选的"本期角度"，会交给 GPT。也可以用命令加，顺便放一张画像：

```powershell
.\.venv\Scripts\python.exe main.py add 曾国藩 --note "结合冰鉴讲识人" --image D:\图片\曾国藩.jpg
.\.venv\Scripts\python.exe main.py topics      # 查看待发队列、谁有画像
```
画像会存到 `assets/people/人名.jpg`，直接把图片按人名放进这个文件夹也一样。

## 流程

```
工作台/API/GPT ─┐
data/topics.txt ─┴▶ 人物 ──▶ GPT 文案(JSON) ──▶ edge-tts 逐句配音（拿到每句时长）
                              │
  上传画像 / 维基真实画像 ──▶ GPT 视觉定位人脸 ──▶ 裁剪 ──▶ AI 修图(照片) ──▶ 画面 + 逐句字幕（ffmpeg）
                                                                                    │
                        video.mp4 + cover.jpg + meta.json ──▶ biliup 投稿 ──▶ data/history.json
```

每期产物在 `output/任务ID_人名/`：`script.json` 文案、`audio/` 配音、`portrait.png` 处理后的画像、`video.mp4`、`cover.jpg`、`meta.json` 投稿信息、`upload.log`。

## 第一次使用（按顺序来）

```powershell
cd D:\bili-mianxiang
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # 1. 装依赖（含 ffmpeg），生成 .env（已装好可跳过）
notepad .env                                                    # 2. 填 OPENAI_API_KEY / OPENAI_BASE_URL
.\.venv\Scripts\python.exe main.py check                        # 3. 检查环境
.\.venv\Scripts\python.exe main.py make-character               # 4. 生成 3 张看板娘候选，挑一张
.\.venv\Scripts\python.exe main.py run --person 曾国藩 --no-upload   # 5. 真实生成一期，看 output\ 里的效果
powershell -ExecutionPolicy Bypass -File scripts\get_biliup.ps1     # 6. 下载投稿工具 biliup
powershell -ExecutionPolicy Bypass -File scripts\login_bilibili.ps1 # 7. 选「扫码登录」，用 B站 App 扫码
```

8. 在本机注册或更新日更任务：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1
```

用项目 Python 执行 `-m facecast.daily --preview` 可以验证联网选题。每日选题、成片位置和投稿回执保存在 `data/daily`。

**手动批量方式：一次生成一周，交给 B站定时发布（电脑不用天天开）**
```powershell
.\.venv\Scripts\python.exe main.py batch --days 7
```
按队列顺序生成，定时到 `upload.publish_time`（北京时间，默认 19:00）依次发布，最多提前 14 天。

## 常用命令

| 命令 | 作用 |
|---|---|
| `main.py run` | 发队列里下一个人；`upload.enabled=true` 时自动投稿，当天已发过会跳过 |
| `main.py run --person 苏轼 --note "讲他的长脸"` | 临时指定人物（不动队列） |
| `main.py run --no-upload` / `--upload` / `--force` | 只生成 / 本次强制投稿 / 今天发过也再发 |
| `main.py run --mock` | 不调 GPT，用内置示例离线试跑 |
| `main.py add 人名 --note 角度 --image 图片` | 加人到队列 |
| `main.py topics` | 查看待发队列 |
| `main.py upload output\xxx --at "2026-11-28 07:00"` | 手动投稿某一期（可定时） |
| `main.py batch --days 7` | 批量生成并定时发布 |
| `main.py make-character --n 3` | 生成看板娘候选图 |

投稿失败时，下次 `run` 会自动复用那一期，不会重复花 API 钱。

## 配置要点（config.yaml）

- `openai.text_model` / `reasoning_effort`：选题、核查、照片分析和文案共用的模型（默认 `gpt-6.3-astra`）及写稿推理挡位（默认 `xhigh`）。用 `main.py models 6.3` 查接口上准确的模型 ID
- `tts.provider`：`edge`（免费，默认女声晓晓）/ `openai`（GPT 配音）
- `tts.narration_tempo` 默认为 `1.10`。日更、工作台和命令行新渲染时，旁白连同句间停顿保音高变速，字幕按新音轨对齐，配乐按原速混入。给单次 `run --no-upload` 加上 `--narration-tempo 1.30` 即可试另一档。
- `kepu.*`：看板娘、人物画像目录、底色、字幕大小位置、封面对焦位置
- `upload.tid`：分区，默认 228（知识·人文历史）；B站分区改版后若报分区错误，换成创作中心里显示的分区 ID
- 栏目固定使用 PeriTune 的《Sakuya》。`video.bgm_file` 指定音频文件，`video.bgm_credit` 写入新成片简介。

## 费用估算

日更会检索资料、看图写稿并复核，修稿会增加调用次数。正式配音使用免费的 edge-tts，已有录音按句复用。

## 风险提醒

肖像部分给出能在原图上找到依据的视觉判断。使用民俗术语要注明出处，生平与贡献依机构资料或原始记录核对。所有人物均遵循相同规则，避免从相貌推断性格、能力、健康、命运或个人经历。

其他由你把关：
- 近现代政治人物审核风险很高。画像注意版权，在世人物的照片有肖像权问题。
- 按《人工智能生成合成内容标识办法》，视频左上角保留"AI生成"小字，简介里有一句 AI 创作说明（这是法规要求，不是内容限制）。投稿后可在创作中心勾选"作者声明：使用 AI 合成技术"。
- `secrets/cookies.json` 是你的 B站登录凭证，不要外传；失效后重新运行 `login_bilibili.ps1`。
- 想把每期加进同一个合集，在 B站创作中心建好「一日一面相」合集后手动添加（biliup 暂不支持自动加合集）。
