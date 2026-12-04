<img src="fn-app-scheduler/ICON_256.PNG" alt="定时启停图标" width="72">

# 定时启停

给飞牛应用和 Docker 容器设置启动、停止时间。qBittorrent 备用速度设成 1，做种时还是可能唤醒硬盘。MoviePilot 定时扫库，也可能把刚休眠的硬盘叫醒。可以把这些应用安排在白天运行，晚上自动停止。NAS 照常开着，关掉网页后计划仍会执行。

[下载安装包](https://github.com/autool/fn-app-scheduler/releases/latest) · [使用指南](docs/USAGE.md) · [更新记录](CHANGELOG.md)

## 功能

- 从已安装的飞牛应用和 Docker 容器中选择目标，设置定时启动或停止。
- 同一条计划可以安排中午启动、晚上停止。支持每天、工作日、自选星期、每月指定日期、单次执行和固定间隔。
- 用「每天启停」模板快速创建计划，也可以逐条设置动作和时间。
- 给 Docker 容器安排拉取镜像和重建，或设置为只有镜像更新时才重建。同一时间触发的子任务按列表顺序执行。
- 查看上次和下次执行时间，随时停用计划、手动执行或查看结果。
- 临时跳过下次或暂停到指定时间，预览未来 24 小时的动作和冲突。
- 支持开机恢复、计划复制及备份导入导出。

## 界面

![定时任务列表](snapshot/tasks.png)

![飞牛影视每天 12:00 启动，22:00 停止](snapshot/task-editor.png)

## 安装

需要 **fnOS 1.1.3100 或更新版本**，并从飞牛应用中心安装 **Python 3.12**。管理容器时，还需要启动飞牛上的 Docker 服务。

1. 从 [GitHub Releases](https://github.com/autool/fn-app-scheduler/releases/latest) 下载 `.fpk` 安装包。
2. 用飞牛管理员账号打开 **应用中心 → 手动安装**，选择安装包。
3. 从飞牛桌面打开 **定时启停**，点击 **新建任务**。

升级和安装包校验见 [安装指南](docs/INSTALL_FNOS.md)。启停示例、容器更新及硬盘休眠见 [使用指南](docs/USAGE.md)。

## 从源码构建

前端使用 Vue 3、TypeScript 和 Antdv Next，后台使用 Python。准备 Node.js 22.12+、Python 3.12 和飞牛官方 `fnpack`。

```bash
git clone https://github.com/autool/fn-app-scheduler.git
cd fn-app-scheduler
npm --prefix frontend ci
npm --prefix frontend run build
fnpack build --directory fn-app-scheduler
```

运行测试

```bash
npm --prefix frontend test
python3 -B -m unittest -v test_powerplan
```

## 项目目录

| 路径 | 内容 |
| --- | --- |
| [`frontend/`](frontend/) | Vue 界面 |
| [`fn-app-scheduler/`](fn-app-scheduler/) | 飞牛应用包目录，含后台服务和生命周期脚本 |
| [`docs/`](docs/) | 安装、使用和发布文档 |
| [`snapshot/`](snapshot/) | 界面截图 |
| [`scripts/`](scripts/) | 发布附件生成脚本 |

打包和发布流程见 [发布指南](docs/RELEASE.md)。

## 反馈与贡献

欢迎反馈问题或提交 Pull Request。反馈时请写上 fnOS 版本、应用版本和复现步骤。图标缺失时，可以附上飞牛应用包名或 Docker 镜像名。 [GitHub Issues](https://github.com/autool/fn-app-scheduler/issues)

维护者 [autool](https://github.com/autool)。

## 许可证

项目代码采用 [MIT 许可证](LICENSE)。第三方依赖和图标适用各自的许可证，图标来源见 [图标说明](frontend/public/icons/SOURCES.md)。
