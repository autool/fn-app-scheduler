# 版本发布

1. 更新应用和前端的版本号，同步填写安装包 `manifest` 的 `changelog` 和 [CHANGELOG.md](../CHANGELOG.md)。
2. 按 [从源码构建](../README.md#从源码构建) 打包，并在飞牛应用中心验证安装或升级。
3. 在仓库根目录运行下方命令，路径改成待发布的 FPK。

```bash
python3 scripts/prepare-release.py /path/to/fn-app-scheduler.fpk --output dist
```

脚本会核对安装包和源码清单的应用标识、版本号，然后生成发布说明、版本化安装包和 SHA-256 校验文件。以 0.1.1 为例会生成以下文件。

| 文件 | 用途 |
| --- | --- |
| `fn-app-scheduler-0.1.1.fpk` | 飞牛安装包 |
| `fn-app-scheduler-0.1.1.fpk.sha256` | 安装包校验文件 |
| `release-v0.1.1.md` | GitHub Release 标题和正文 |

在 GitHub 创建 Release 时，标签和标题使用对应版本，例如 `v0.1.1` 和「定时启停 v0.1.1」。把 Markdown 首行下方的内容贴到正文，上传 FPK 和校验文件。
