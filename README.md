<img src="fn-app-scheduler/ICON_256.PNG" alt="定时启停图标" width="72">

# 定时启停

给飞牛 NAS 上的应用和 Docker 容器排时间。比如让 qBittorrent 白天运行、晚上停止，让 MoviePilot 把媒体扫描集中在白天。计划由 NAS 后台执行，关掉浏览器后仍然生效。

[下载安装包](https://github.com/autool/fn-app-scheduler/releases/latest) · [反馈问题](https://github.com/autool/fn-app-scheduler/issues)

## 功能

- 直接选择已安装的飞牛应用或 Docker 容器。应用图标读取 NAS 上的原图，Docker 支持离线图标及在线匹配。
- 一条计划可以设多个时间，支持每天、工作日、自选星期、每月指定日期、单次执行和固定间隔。
- 为同一目标添加多个子任务，分别指定执行时间，并调整执行顺序。
- 查看上次和下次执行时间，一键启停计划，也可以手动执行和查看结果。
- 界面适配宽屏和窄窗口，支持浅色、深色和跟随飞牛外观。

## 安装

需要 **fnOS 1.1.3100 或更新版本**，并从飞牛应用中心安装 **Python 3.12**。管理容器时，还需要启动飞牛上的 Docker 服务。

1. 从 [GitHub Releases](https://github.com/autool/fn-app-scheduler/releases/latest) 下载 `fn-app-scheduler.fpk`。
2. 用飞牛管理员账号打开 **应用中心 → 手动安装**，选择安装包。
3. 从飞牛桌面打开 **定时启停**，点击 **新建任务**。

当前提供未签名测试包，设备需支持手动安装。使用旧包名 `fn-powerplan` 的测试版数据保存在旧应用中。 [飞牛应用签名文档](https://developer.fnnas.com/docs/quick-started/app-signing/)

## 使用示例

### 白天启动 qBittorrent，晚上停止

1. 新建任务，选中 qBittorrent 应用或容器。
2. 添加两条每天执行的时间规则，分别设为 **07:00** 和 **23:00**。
3. 添加 **启动** 和 **停止** 两个子任务，分别绑定 07:00 和 23:00。
4. 保存后，在任务列表查看下次执行时间。每个子任务的结果都能在 **执行记录** 里查到。

### 定时更新 Docker 容器

把子任务排成 **停止 → 拉取镜像 → 重建容器 → 启动**。重建要求原 Compose 配置可读，且目标是单实例服务。原有挂载卷会继续使用。某一步失败时，后续步骤会跳过。 [Docker Compose 文档](https://docs.docker.com/reference/cli/docker/compose/up/)

## 硬盘为什么反复休眠、唤醒？

- **qBittorrent 备用速度设为 1，硬盘还是会醒？** 限速只控制传输速度。做种仍会读取文件，下载仍会写入文件。 [qBittorrent 备用限速文档](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29#get-alternative-speed-limits-state)
- **MoviePilot 的定时任务会扫描硬盘吗？** 取决于任务和插件的配置。扫描下载目录、监控媒体目录或刷新媒体库时，访问到的硬盘可能被唤醒。 [MoviePilot 插件说明](https://github.com/jxxghp/MoviePilot-Wiki/blob/main/plugin.md)

如果后台隔一段时间就访问一次休眠盘，硬盘可能反复启动。给相关应用排好运行时间，NAS 可以一直开着，也省下每天手动启停的操作。定时启停空闲时在内存里检查计划，启动服务、读取目标、保存或执行任务时仍可能访问硬盘。 [飞牛硬盘休眠说明](https://help.fnnas.com/articles/v1/volume/hibernate)

## 从源码构建

前端使用 Vue 3、TypeScript 和 Antdv Next，后台使用 Python。准备 Node.js 22.12+、Python 3.12 和飞牛官方 `fnpack`。

```bash
git clone https://github.com/autool/fn-app-scheduler.git
cd fn-app-scheduler
npm --prefix frontend ci
npm --prefix frontend run build
fnpack build --nosign --directory fn-app-scheduler
```

运行测试：

```bash
npm --prefix frontend test
python3 -B -m unittest -v test_powerplan
```

| 目录 | 内容 |
| --- | --- |
| [`frontend/`](frontend/) | 界面、任务编辑器和离线图标 |
| [`fn-app-scheduler/app/`](fn-app-scheduler/app/) | 调度、执行记录与飞牛网关接口 |
| [`fn-app-scheduler/cmd/`](fn-app-scheduler/cmd/) | 应用生命周期脚本和本机执行器 |

## 反馈与贡献

欢迎通过 [Issues](https://github.com/autool/fn-app-scheduler/issues) 反馈问题，或提交 Pull Request。反馈时请写上 fnOS 版本、应用版本和复现步骤。图标缺失时，可以附上飞牛应用包名或 Docker 镜像名。

维护者 [autool](https://github.com/autool)。仓库暂未附许可证，随包第三方图标的来源见 [图标说明](frontend/public/icons/SOURCES.md)。
