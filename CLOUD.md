# 私有运行与恢复

公开仓库保存可复用代码、素材、可移植的历史与去重索引。归档与私有运行环境分开管理。仓库本身不创建云任务，下面的时刻表也不会自动生效。

## 恢复历史成片

[2026-12-13 归档](https://github.com/john-wang880/bili-mianxiang/releases/tag/archive-20261213) 共 23 个独立 ZIP，另有 manifest.json。清单 SHA-256 为 7ec3e47e868b075a896a4f5ef782497e3b9c15a67fc3ece86f348620c74e4886。可用浏览器下载，也可在仓库根目录执行以下命令。恢复脚本仅用 Python 3.11+ 标准库，目标目录必须尚不存在。

```sh
gh release download archive-20261213 -R john-wang880/bili-mianxiang --dir ../facecast-archive --pattern 'backup-*.zip' --pattern manifest.json --pattern 'earlier-edits.*'
python3 cloud/restore.py ../facecast-archive ../facecast-recovered
```

恢复后 project/ 为原版，review/ 是试听、相书和审阅材料。脚本会检查固定清单、每卷摘要、路径、安全写入和每个文件写入后的摘要。原版配置开启自动投稿，勿直接接入凭据。历史登录状态、密钥、未经处理的日志、缓存、可重新安装的依赖和工具均不在归档中。历史记录包含已撤稿、加更与制作中任务，不代表目前公开可播的数量。原图、作者与音乐的具体使用条件见 [CREDITS.md](CREDITS.md) 和各期元数据。

可选补充卷 earlier-edits.zip 和 earlier-edits.json 包含主归档之外的 297 项旧稿、制作记录、音轨和测试视频。与主卷放在同一文件夹时自动恢复到 earlier-edits/。其中有重复人物、早期字幕和无声中间视频，仅供核对版本，不能用于日更队列。

## 构建与离线验收

在 [Codex Cloud 私有环境](https://learn.chatgpt.com/docs/environments/cloud-environments) 选择受信任的仓库版本。环境构建和外部贡献测试均不加载账号或凭据。使用 Linux x86_64、Python 3.11–3.13、ffmpeg、fonts-noto-cjk、tzdata。以下命令在已安装这些系统依赖的项目根目录运行。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python cloud/install_biliup.py
.venv/bin/python -m unittest discover -s tests
.venv/bin/python cloud/run.py check
.venv/bin/python cloud/run.py mock
```

安装器只接受固定 SHA-256 的上游 Linux v0.2.4 包。check 和 mock 都会从历史种子建临时目录，不读生产状态。mock 用示例文字和静音音轨生成低分辨率测试片，混入原速 Sakuya，完整解码后自动清理。真实语音的默认倍率为 1.10×。渲染、标题、数字年份字幕、相书对照、肖像授权和 AI 声明继续使用原代码。

## 启用前核对

1. 仅使用私有运行环境。在不同任务间挂载同一个可写、加密、支持文件锁的持久目录，把 FACECAST_STATE_DIR 设为其绝对路径，必须在仓库外。普通云任务的临时工作区或环境模板不能保证跨任务同步。若无法挂载或提供等效状态存储，先保持停投。
2. 只在首次部署时，在空的私有目录上执行 `.venv/bin/python cloud/run.py init`。从另一个独立任务运行 `.venv/bin/python cloud/run.py check-state`，验证状态、回执及日更目录可读。确认与 B 站创作中心一致，补齐快照后新增的投稿。切勿把 init 放入启动脚本。丢失状态时从最近的私有备份恢复，避免用老快照覆盖新回执。
3. 只给正式任务配置个人保险库。OPENAI_API_KEY 可按目标 HTTPS 域设置网络密钥，使用官方端点时无需设置 OPENAI_BASE_URL。BILI_COOKIES_JSON 用项目限定的个人加密环境变量传递完整的登录 JSON，不能用代理占位值代替。首次启动写入私有目录，以后优先使用刷新过的文件。登录失效应重新绑定。不要把登录内容放入提示词、公开日志、仓库、镜像或 Release。
4. 在受控环境验证 OpenAI、Wikipedia、Wikidata、Wikimedia、微软配音和 B 站投稿所需网络访问，确认账号身份、配额、合法图源和当日稿件。工作台只供私有访问，不向公网暴露其接口。只运行已审核的代码版本，禁止在外部 PR 中注入生产凭据。
5. 只允许一个调度器和一个状态卷。确认旧调度已停，才把 FACECAST_ENABLE_PUBLISH 设为 yes，仅给正式任务。每日运行同一命令 `.venv/bin/python cloud/run.py daily`。北京时间 09:00 选题和制作，18:00 复查备片，19:00 投稿，对应 UTC 01:00、10:00、11:00。原程序仅在北京时间 19 点这一小时允许提交。回执不明确时检查创作中心，再处理 submitting，禁止自动重投。

保留私有状态目录中的 data、output、assets 和更新后的登录文件。定期做加密备份。要停用时先关闭调度并撤掉 FACECAST_ENABLE_PUBLISH，不删除回执。

