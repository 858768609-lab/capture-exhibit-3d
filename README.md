# Capture Exhibit 3D · 实拍展件三维重建

从多角度照片或手持绕拍视频出发，先核对灰模，再把实拍纹理固定到表面。适合根雕、木雕等单件藏品的三维重建、旧模型返工和交付前复核。

A Codex skill and local tools for checking 3D exhibits against held-out photos, baking registered textures, exporting Blender and GLB assets, and building a self-contained HTML viewer.

[技能说明](SKILL.md) · [选帧方法](references/video-keyframes.md) · [输入格式与完整命令](references/review.md) · [木雕复核案例](references/wood-cases.md)

## 雷击木实拍案例

[**旋转 10 号 · 焦顶大分叉木**](https://858768609-lab.github.io/capture-exhibit-3d/)　 ·　[**旋转 12 号 · 弧身多枝木**](https://858768609-lab.github.io/capture-exhibit-3d/12.html)　 ·　[查看同倍率对照与核验记录](examples/wood/)

<a href="https://858768609-lab.github.io/capture-exhibit-3d/"><img src="examples/wood/10.jpg" width="40%" alt="10 号焦顶大分叉木，打开三维展示"></a> <a href="https://858768609-lab.github.io/capture-exhibit-3d/12.html"><img src="examples/wood/12.jpg" width="40%" alt="12 号弧身多枝木，打开三维展示"></a>

试着把 10 号转到侧面，看弯枝锯口的走向。切换灰模，再对照原片，看看哪些裂纹主要靠贴图呈现。12 号可以沿着弧背的长槽找孔眼。两件都能在浏览器里直接查看，单件模型约 18–19 MB。

## 安装与调用

把仓库克隆到个人技能目录。如果已经装过同名技能，请先对比两个版本，保留自己的案例和配置。

```sh
git clone https://github.com/858768609-lab/capture-exhibit-3d.git ~/.codex/skills/capture-exhibit-3d
cd ~/.codex/skills/capture-exhibit-3d
```

在新的 Codex 会话中试试这条指令，把素材路径换成自己的文件。

> 用 $capture-exhibit-3d 复核这件根雕。素材是 capture.mp4 和 current.glb。先列出整件要核对的部位，选出独立留照，检查灰模的叉口和底面，再决定哪些地方需要修形或补纹。请保留原版，交付同倍率对照和可离线打开的网页。

**已有 GLB 时**，只用 Python 标准库就能打包查看器。在技能目录运行下面的命令，预览图应与模型对应。GLB 需内嵌资源，不依赖 Draco、Meshopt 或 KTX2 解码器。

```sh
python scripts/build_offline_viewer.py --glb model.glb --preview preview.png --output exhibit.html --id 01 --name "木雕样件"
```

用支持 WebGL 2 的浏览器打开 `exhibit.html`。网页内嵌模型、预览图和查看器，收件人可以下载原始 GLB。对外分享前，请确认模型、来源标签及可选的对照链接都适合公开。

## 从实拍开始

仓库提供工作流程和分步工具。只有原片时，需另行完成相机标定、掩膜制作、网格重建和 UV 展开。这里没有集成一键视频建模引擎。

| 步骤 | 输入与输出 | 工具 |
| --- | --- | --- |
| 选帧 | 从整段视频筛出形体参考、清晰纹理和独立留照 | [逐部位选焦](references/video-keyframes.md) |
| 检查轮廓 | 网格、机位和可见区域 → 边缘叠图、双向像素偏差 | [check_silhouette.py](scripts/check_silhouette.py) |
| 烘焙贴图 | 已标定实拍、掩膜、网格和 UV → 颜色、主来源、直接投影掩膜 | [bake_registered.py](scripts/bake_registered.py) |
| 统计来源 | 逐像素权重图 → 按三维表面积加权的来源占比 | [surface_coverage.py](scripts/surface_coverage.py) |
| 导出与复开 | 网格和贴图 → 可编辑 .blend、内嵌纹理 GLB、复核记录 | [package_surface.py](scripts/package_surface.py) · [review_model.py](scripts/review_model.py) |
| 离线展示 | GLB 和预览图 → 单文件 HTML，支持旋转、缩放和指定观察点 | [build_offline_viewer.py](scripts/build_offline_viewer.py) |

## 本地测试

建议使用 Python 3.12 和独立虚拟环境。烘焙需要 Windows .NET Framework 的 C# 编译器，或其他平台上的 Mono 和 mcs。导出与复开测试使用 Blender 4.3.2。如果 Blender 不在 PATH 中，将最后一行的第二个 `blender` 替换为可执行文件的绝对路径。

```sh
python -m pip install -r requirements.txt
python tests/smoke.py
python tests/smoke.py --blender blender
```

测试临时生成带有偏心色块的平面，检查轮廓、贴图方向与覆盖率。指定 Blender 后，还会复开两种模型并逐字节核对网页内嵌的 GLB。测试不需要真实藏品资料。Windows 保持亮屏脚本为可选工具，使用前请阅读[保存与恢复步骤](references/review.md#息屏设置的保存与恢复)。

## 如何判断能否交付

制作前列出能代表整件的核验部位，覆盖整件、正反侧、两端、底面、关键特征和最薄弱处。每个部位都要用未参与该部位定形、取纹或调色的原帧，在同机位、同裁切、同倍率下核对灰模与着色模型。

- 形体和纹理都能在原位对应，才计为一个可追踪部位。看不到的区域保留在分母中。
- 默认成品门槛为可追踪部位占比至少 **80%**，并在复开最终模型后确认无连续大块模糊。两项缺一，保留为研究版。
- 举例说，10 个部位中有 8 个能对回原片，可追踪率为 80%。这个值不能说明实拍纹理覆盖了 80% 的表面积，也不能推算毫米级尺寸精度。

## 许可

技能文档与原创代码采用 [MIT 许可证](LICENSE)。离线查看器中的第三方组件保留[各自的许可与署名](THIRD_PARTY_NOTICES.txt)。[公开案例](examples/wood/)及 gh-pages 分支中的展件图像、视频、模型和纹理仅供展示和个人查看，不在代码的 MIT 授权范围内。完整拍摄素材与可编辑工程未公开。
