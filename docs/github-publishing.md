# 上传 GitHub 与交付组员

本次提供独立源码 ZIP 与行情 ZIP。推荐使用 `.dist/github-ready` 的干净源码目录首次发布：其中没有原仓库 `.git` 历史、环境目录、个人配置或数据。原工作区仍保留历史与本地记录，不需要删除或重写。

## 1. 建立 GitHub 空仓库

在 GitHub 新建仓库，例如 `auto-agent`。组内协作可先选 Private，再邀请组员。不要在网页勾选自动创建 README、.gitignore 或 License，以免与本地初始化提交冲突。这与 [GitHub 官方导入步骤](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github) 一致。

## 2. 上传干净源码

本次交付目录在 `D:\important\shengyuan\auto_agent\.dist\github-ready`。如果拿到的是源码 ZIP，先解压到一个新的源码目录，再执行同样操作。

```powershell
Set-Location D:\important\shengyuan\auto_agent\.dist\github-ready
git init -b main
git add .
git diff --cached --stat
git status --short
git commit -m "Prepare quant research workspace for team collaboration"
git remote add origin https://github.com/你的用户名/auto-agent.git
git push -u origin main
```

把远程地址替换为你创建的真实仓库地址；身份验证按 Git Credential Manager / GitHub 浏览器提示完成。若 Git 提示没有提交身份，仅在当前仓库设置：

```powershell
git config user.name "你的名字"
git config user.email "你的提交邮箱"
```

再执行 commit 与 push。`MANIFEST.json` 是源码包的交付校验清单，可随首次发布保留；后续修改后它只代表原始 ZIP 内容，不代表最新 Git 提交。

## 3. 原工作区保留历史的备选方式

如果希望连同当前仓库的已有提交历史一起上传，可以在项目根目录执行：

```powershell
git status --short
git add README.md backend frontend docs models scripts .github .env.example .gitignore .gitattributes CONTRIBUTING.md SECURITY.md
git diff --cached --stat
git commit -m "Separate datasets and prepare team distribution"
git remote -v
```

当前整理未修改远程、没有 commit 或 push。确认远程尚不存在时再 `git remote add origin ...`；已有远程不要直接覆盖。推送当前分支可用 `git push -u origin HEAD`。`.gitignore` 不会删除已经存在于旧提交中的文件；源码快照方式更适合只交付当前版本。

## 4. 数据单独发送

把 `auto-agent-datasets.zip` 与 `auto-agent-datasets.zip.sha256` 通过组内文件分享渠道发送。不要提交到 Git，也不要用 `git add -f` 绕过忽略规则。GitHub 普通仓库会阻止大于 100 MiB 的单文件，详见 [GitHub 大文件说明](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)。

让组员按根 README：克隆仓库 → 创建 Python 环境 → 安装依赖 → 校验解压数据 → 配置 `.env` → doctor → 构建前端 → 启动服务。每位组员使用自己的 DeepSeek Key 和个人运行目录。

## 5. 后续团队维护

后续在选定的开发仓库正常提交和推送，不要两份工作区交替修改后直接覆盖。源码包是首次交付快照，GitHub 仓库成为后续协作来源；行情更新用新文件名的数据包和 checksum 单独发布。`.github/workflows/ci.yml` 将在 GitHub 上运行离线回归和前端构建；首次云端执行仍取决于 Actions 环境与依赖源可用性。
