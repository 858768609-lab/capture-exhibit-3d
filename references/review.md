# 实际运行和判读

## 息屏设置的保存与恢复

仅在 Windows 用户主动要求长任务保持亮屏时，用同一个工程状态文件保存电源计划 GUID 和接电、电池两种显示关闭时间，然后将该计划的显示关闭时间设为“从不”。编译、重建或烘焙跨多个命令时，始终沿用这份状态。结束、暂停、错误退出或用户叫停时立即恢复，恢复后核对原值。恢复前先检查哪个计划当前生效，以免切掉用户期间选择的新计划。单条长任务可用 PowerShell `try/finally` 保证清理。

```powershell
& .\scripts\screen_timeout.ps1 -Action Hold -State './screen-state.json'
# 在建模结束、暂停或中止时运行
& .\scripts\screen_timeout.ps1 -Action Restore -State './screen-state.json'
```

如果执行环境无法修改电源计划，记录实际状态并继续建模。恢复失败时保留状态文件供重试。

## 从已标定照片烘焙

输入是三角网格、有边距的非重叠 UV、无畸变的实拍照片、同画幅的可用木体掩膜，以及网格坐标下的相机。网格及 UV 文件见下文。每张照片中物体须在相机前方，面绕序朝外。相机 JSON 采用下文轮廓工具相同的约定。运行需要 NumPy、Pillow、OpenCV，以及 Windows 自带的 .NET Framework C# 编译器，其他平台可用 Mono。随技能提供的光栅化器在临时工作目录编译。

```json
{"geometry":"mesh.npz","uv":"atlas.npz","uv_origin":"top","depth_tolerance":0.002,"padding_px":8,"views":[{"photo":"a.jpg","camera":"a.json","valid":"a-wood.png"},{"photo":"b.jpg","camera":"b.json","valid":"b-wood.png"}]}
```

```powershell
python scripts/bake_registered.py views.json --out bake/preview --size 1024
```

`depth_tolerance` 以模型单位计，按当地投影和深度噪声选取。示例值适用于部分米制近景。工具对每台相机计算第一层三角形深度，按入射角、可用区边缘和深度相符程度赋权，融合低频颜色、保留最佳直接观测的高频。可给单个机位添加 `weight`、零至一的逐顶点 `vertex_weight`（NPY）、经实拍重叠统计得到的 `gain_rgb`。几何清楚但原片模糊时，降低对应机位权重。

输出 `color.png`、主来源编号 `source.png`、直接投影二值图 `registered.png`。灰色无覆盖区用来发现证据缺口。如清单提供同 UV、同尺寸的 `fallback` 图片，则用其填空，来源仍记为零。先目检正侧、背侧、凹槽和剪影，再把通过的颜色图写入模型。拍摄像素只要存在轻微空间错配，多机位平均也会使木纹发糊。这种情况先修姿态、局部形体或来源区域。

## 打包烘焙网格

用 Blender 4.3 后台运行。JSON 中的路径相对于清单。几何是对象局部的 Blender Z-up，采用下文 NPZ 约定。需要保持场景位置时，清单可附 4×4 的 `matrix_world`。多材质的 UV NPZ 还可存整型 `face_material[M]`，每个数对应一个材质索引。可选的 `normal` 是切线空间法线贴图。生成器输出一个平滑着色的单体网格。有雕刻层、骨骼或专门展陈灯光的原工程优先就地保留这些编辑信息。

```json
{"name":"展件研究版","geometry":"mesh.npz","uv":"atlas.npz","uv_origin":"top","materials":[{"name":"实拍木纹","base_color":"color.jpg","roughness":0.85}]}
```

```powershell
blender -b --python-exit-code 1 -P scripts/package_surface.py -- surface.json --out variants/new
```

## 打开最终资产

下面的命令在技能目录运行，输入文件和输出目录可用绝对路径。把 `blender` 替换为本机 Blender 可执行文件。脚本验证的是可见网格与直接图像节点，复杂嵌套节点或程序材质应另查其最终着色结果。

```powershell
blender -b --python-exit-code 1 -P scripts/review_model.py -- model.glb --out checks/glb
blender -b --python-exit-code 1 -P scripts/review_model.py -- model.blend --out checks/blend
blender -b --python-exit-code 1 -P scripts/review_model.py -- model.glb --out checks/side --render --view 145 18
```

`review.json` 包含文件哈希、网格面数、包围盒、UV、贴图尺寸和打包图像内容哈希。`materials` 按活动输出的节点连接分别列出颜色、法线、自发光和未连接的图片。嵌套节点组、混合权重、UV 变换或遮挡仍要看实际渲染。单位沿用资产。文件采用 Blender 世界 Z-up。试图默认为方位零朝向物体的 −Y 面。比较前后版时给两次运行同样的 `--look-at X Y Z --span S --view AZ EL --width W`，否则各自自动取景只适合整件预览。导出时 UV 缝可能拆点，按空间位置与拓扑核对。渲染近景要使用源照片能支持的像素密度。

## 留出机位轮廓

运行环境需要 NumPy、OpenCV 和 Pillow。输入 NPZ 存模型局部坐标 `v[N,3]`、三角形 `f[M,3]`（也支持大写键）。相机 JSON 有 `width,height,K,R,t` 或 `width,height,K,R,C`。约定 `X_camera=R @ X_model+t`，相机看向 +Z，图像 y 向下。使用光心时 `t=-R@C`。先移除镜头畸变，网格和相机使用同一个三维坐标。若采用裁切或缩图，焦距与主点都要随仿射变换更新。

```powershell
python scripts/check_silhouette.py --mesh mesh.npz --camera camera.json --observed wood.png --roi tip-region.png --ignore hand.png --photo registered-photo.png --out checks/held-tip
```

白色木体、白色评测区域、白色遮挡分别放在 `--observed`、`--roi`、`--ignore`。后两者可省略。实测木缘用青色，模型投影用橙色虚线。统计排除照片的裁切边及遮挡邻域。报告含双向边缘距离中位数与 P90、区域内 IoU。边缘数为零时该方向无可测值。局部贴图精度还要拿保留的木纹特征和同倍率照片单独检验。保留相机固定条件，若为旧模和新模重新分别拟合相机，须标注并同时提供共用机位的比较。

## 区分纹理覆盖和表面积

UV 可以给重点部位更大空间，直接数彩色纹理像素会高估这些区域的表面积。烘焙时另存一张与彩色图对齐的灰度权重图，0 表示无定位，255 表示完全使用已定位照片。单张 UV 图集可用下列脚本在每个三角形上分层采样并以空间面积加权。透明扩边、狭小 UV 岛和量化会带来估算误差，可将细分加倍检查稳定性。多图集按材质分别运行后，按各自面积合并。

```powershell
python scripts/surface_coverage.py --mesh mesh.npz --uv atlas.npz --uv-origin top --confidence camera-weight.png --out checks/surface-coverage.json
```

UV NPZ 支持三角角点坐标 `corners[M,3,2]`，或顶点 UV `uv[N,2]` 加三角索引 `uf[M,3]`。若有 `mapping` 还会检查是否保持几何点序。将权重统计与独立实拍对照一起解读。未定位的清楚木纹可保留为参考；只有能复核到同一表面的直接观测才计入实拍覆盖。

## 离线网页

```powershell
python scripts/build_offline_viewer.py --glb model.glb --preview checks/side/01-photo.png --output exhibit.html --id 01 --name 木雕样件 --source sample.mp4 --version 实拍研究版
```

预览图用本次模型的真实试图。可指定 `--brand`、`--evidence 对照图.jpg` 和 `--views 观察点.json`。观察点 JSON 是 `[{"name":"局部名称","at":[0,0,0],"dir":[0,0,1],"width":0.12}]`，将示例数字替换为实际模型参数。`at` 是 GLB 在网页 Y-up 世界坐标中的表面位置，`dir` 从目标指向相机，`width` 使用该模型单位。要复现实拍相机可用 `eye`（同一世界坐标的光心）、`hfov`（度）代替 `dir/width`，两类视图都可给 `up`。整件实拍默认上向用 `--front-up X Y Z`。网页内嵌模型和运行时，选择外部实拍对照时另带链接目标。断网验证网页载入的哈希和点击下载出的 GLB 哈希，并在移动和松手细化期间分别取证。

从最终网页分别打开整件和滚转过的实拍局部。对近侧木纹地标做上下左右拖动，观察它在屏幕上是否和输入同向，检查另一轴的串动。复验鼠标、单指、双指缩放、由两指转回单指、视角切换和复位。原纹、普通着色、光追共享相机时也逐模式检查。光追验收读取移动中实际帧与停止后的细化，用同一视口、硬件和输入说明整件与近景表现。触控模拟和手机姿态输入分别记录。使用带实拍上向的相机时，要同步更新 OrbitControls 的上向变换及键盘旋转的坐标基底。
