# 飞牛定时启停

当前版本 **0.1.0**。

在飞牛 NAS 上定时启动或停止应用和 Docker 容器。一条计划可以设置多个执行时间，把启动、停止、拉取镜像和重建容器排成子任务。计划保存在 NAS 上，退出浏览器后依然执行。

飞牛应用直接显示 NAS 上已安装应用的原图。Docker 自带 1,000 款 NAS 自托管应用的离线图标，优先按镜像仓库识别。本地图标库未命中时，会按镜像名和别名匹配 Dashboard Icons 与 selfh.st/icons，找到后缓存。离线或查不到时显示 Docker 图标。

## 硬盘刚睡着，为什么又醒了？

- **qBittorrent 的备用速度设为 1，还是可能唤醒硬盘。** 限速后做种仍会读取文件，下载仍会写入文件。只要 qBittorrent 访问了休眠盘，就有可能把它唤醒。 [qBittorrent 备用限速文档](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29#get-alternative-speed-limits-state)
- **MoviePilot（MP）的定时任务要看它做什么。** 如果配置了定时扫描下载目录、轮询媒体目录，或任务触发的媒体库刷新实际访问了这些目录，所在硬盘就可能被唤醒。 [MoviePilot 插件说明](https://github.com/jxxghp/MoviePilot-Wiki/blob/main/plugin.md)

如果后台任务的访问间隔比硬盘休眠时间长，就可能出现「休眠 → 唤醒 → 休眠 → 再唤醒」的循环。可以把触发访问的应用集中安排在白天运行，夜间停止。飞牛若选择了「有用户登录即唤醒」，登录也会触发系统唤醒。 [飞牛硬盘休眠说明](https://help.fnnas.com/articles/v1/volume/hibernate)

## 一条计划，早上启动、夜里停止

1. 打开「定时启停」，点击 **新建任务**。
2. 新建两条执行时间规则，设为每天 **07:00** 和每天 **23:00**。
3. 为 qBittorrent 添加两个子任务，把 **启动** 绑定到 07:00，把 **停止** 绑定到 23:00。

NAS 可以保持开机，不用早晚手动启停应用。执行记录里可以查看每个子任务的结果。MoviePilot 的设置方式相同。

Docker 容器支持按顺序配置 **停止 → 拉取镜像 → 重建容器 → 启动**。重建使用原来的 Compose 配置，只支持可读取原配置的单实例服务，会沿用已挂载的卷。任一步骤失败，后续步骤会跳过。 [Docker Compose 重建说明](https://docs.docker.com/reference/cli/docker/compose/up/)

定时启停在空闲时从内存检查任务，浏览器刷新状态也从内存读取。启动服务、修改计划、读取目标列表和执行启停时仍可能访问硬盘。

## 安装

需要 **fnOS 1.1.3100 或更新版本**。在飞牛 **应用中心 → 手动安装** 选择 FPK，安装完成后从桌面打开。已装旧版可直接覆盖升级。应用依赖 Python 3.12，管理容器时还需要飞牛上的 Docker 服务已运行。

测试包使用飞牛官方工具构建。设备须支持手动安装未签名测试包。 [飞牛打包文档](https://developer.fnnas.com/docs/cli/fnpack)

## 从源码构建

前端使用 Vue 3、TypeScript 和 Antdv Next。安装 Node.js 22.12+ 和官方 `fnpack`，在仓库根目录执行下面的命令。前端构建时会先运行 TypeScript 类型检查。

```bash
npm --prefix frontend ci
npm --prefix frontend run build
fnpack build --nosign --directory fn-app-scheduler
```

本地测试命令如下。

```bash
python3 -B -m unittest -v test_powerplan
```

本地已验证目标选择、定时规则与子任务顺序、空闲时不打开任务库，以及 Compose 重建后保留命名卷。实际硬盘休眠情况需在飞牛设备上观察。

## 源码结构

- `frontend/src/views` 放定时任务、执行记录和关于页面。
- `frontend/src/components` 放任务编辑、确认和执行详情等页面组件。
- `frontend/src/api`、`domain` 和 `composables` 分别处理请求、数据类型、页面状态和飞牛外观同步。
- `frontend/public/icons` 存放 Docker 常用镜像图标及来源说明，打包后离线可用。
- `fn-app-scheduler` 包含飞牛应用清单、后台服务和应用生命周期脚本。前端构建产物写入 `fn-app-scheduler/app/web`，随 FPK 一起安装。

开发者 **autool**。 [项目地址](https://github.com/autool/fn-powerplan)
