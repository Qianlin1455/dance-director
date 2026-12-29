# Dance Director · 群舞运镜

[English](README.md) · **0.1.0-beta.5** · 在 Codex 中调用 `$dance-reframe`

用一条全景视频剪出有主次的舞台。领舞亮相时靠近，给落脚留空间。手势沿一排人传递时，先让观众看见两端。全队展开时，稳住画面也能把力量留给舞蹈。

![左侧是原幅，右侧是实际导出的运镜成片](examples/preview.webp)

[看 12 秒左右对照](examples/comparison.mp4) · [下载原幅](examples/source.mp4) · [查看镜头计划](examples/plan.json) · [复现示例](examples/README.md)

五位舞者、舞台和动作均为本示例原创。视频带有静音 AAC 音轨，便于复现构图、动作交接和导出过程。音乐理解需要另用有声素材评估。

## Beta.5 更新

- **跟着主角走。** 导演版选镜时，入画人数本身不加分。保住主角的手势和落脚，队形变化或两人交接成为看点时再打开。全员扒舞版仍优先看清每位成员。
- **让倾转跟上动作。** 提膝时顺势转动，落脚时回平。脚本按原片像素比例检查旋转后的四角和动作标记。[用同一段试试水平与倾转](examples/README.md#roll)。
- **看清交接过程。** 两案的起点和终点可以完全相同。选镜时还能查[途中谁的动作离开了画面](skills/dance-reframe/references/compare.md#via)，以及[下一位起手时镜头是否已到位](skills/dance-reframe/references/compare.md#handoff)。

## 谁来做导演

剪辑者或使用 Skill 的智能体听原声、看原幅，决定每句话让观众跟谁、看哪一下。脚本按计划计算轨迹，检查标记过的手脚与路线，生成匿名对照并按原片时刻导出。单独运行脚本不会自动听歌、认人或选镜。数字推近会放大画面，也会放大原始素材的模糊和噪点。

## 先跑通第一条

把**整个发布压缩包**解压到一个新目录，进入同时包含 `director.py` 和 `requirements.txt` 的文件夹，再运行下列命令。准备 64 位 [CPython](https://www.python.org/downloads/) 3.11 至 3.13（含 venv 和 pip），把 [FFmpeg 与 ffprobe](https://ffmpeg.org/download.html) 放入 PATH。推荐近期的 FFmpeg，需含 libx264。转换 HDR 另需 [zscale 和 tonemap](https://ffmpeg.org/ffmpeg-filters.html#tonemap-1)。不需要独立显卡。已在 Windows x64、Python 3.12 环境验证。尚未验证 macOS 和 Linux。系统使用 `python3` 时替换下方命令中的 `python`。

```text
python director.py verify
python director.py setup
python director.py doctor
python director.py demo
```

打开 `demo-output/render/运镜.mp4`。同级目录里有检查报告、轨迹和原幅、计划、成片的同帧对照。预期为 **288 帧、10 段动作标记**。再跑一次用 `python director.py demo demo-2`，保留之前的结果。

- `verify` 用 SHA256SUMS 核对解压文件。解压前可用单独提供的 SHA-256 核对压缩包。这些检查可发现文件变化，不能证明发布者身份。
- `setup` 在当前项目的 `.venv` 中安装[指定版本的依赖](requirements.txt)，由 [pip 核对安装包的 SHA-256](https://pip.pypa.io/en/stable/topics/secure-installs/)，无需手动激活或改全局环境。Python 和 FFmpeg 需提前准备。若 FFmpeg 不在 PATH，把环境变量 `DANCE_DIRECTOR_FFMPEG_DIR` 设为两个程序所在的目录。
- 离线安装用 `python director.py setup --wheels WHEELS`。先在同系统、同架构、同 Python 版本的联网电脑上运行 `python -m pip download --only-binary=:all: -r requirements.txt -d WHEELS`，再复制 WHEELS 文件夹。在线下载超时会自动重试一次，也可以在同一目录重新运行 setup。
- 安装器忽略 [pip 配置文件](https://pip.pypa.io/en/stable/topics/configuration/)和 `PIP_TARGET` 等安装重定向设置。需要私有软件源时，请在当前命令行设置 `PIP_INDEX_URL` 再在线安装。离线安装只在指定文件夹里找依赖。更换安装位置时请重新解压并运行 setup。
- `python director.py test` 运行本地回归测试。合成 HDR 测试需要 FFmpeg 的 libx264 能编码 10 位信号，缺少相应能力时会显示跳过。技术检查后仍要实际看片。

## 让 Skill 剪自己的视频

完成 setup 后运行 `python director.py install`，用 [Codex](https://learn.chatgpt.com/docs/build-skills) 打开解压目录。Skill 安装到当前项目的 `.agents/skills/dance-reframe`，遇到已有不同版本会保留原样。独立使用命令行时可省略安装 Skill。

> 用 $dance-reframe 剪 local/input.mp4，保留原声。领舞回应时让观众看清动作，队形展开前及时交回全景。交接处试两版，再给我看成片。

建议把自己的素材放在 `local/`，输出放在 `work/`。媒体脚本在本机处理文件。使用智能体或外部评审服务时，另行核对它们的数据设置和授权范围。看片包可能含声音、帧图和本机路径，分享前请检查。

## 检查与升级

用 `python director.py --version` 查看启动器版本，`python director.py status` 比较命令行源码和当前项目的 Skill 副本。两者一致时退出码为 0，未安装或不同为 1。未安装时仍可单独使用命令行。

- 推荐把新版本解压到新目录，再按前文核对、配置和安装。保留旧目录及自己的素材、票据和计划。
- 已更新同一项目源码时，先运行 setup 和 status。`python director.py install --update` 只替换可识别且未改动的项目副本，包括原版 beta.3 和 beta.4。旧副本保存在 .agents 下独立的备份目录。遇到本地修改或未知版本会停止，请在新目录对比，保留自己的修改。运行 status 确认一致，再重新打开项目。
- 多案重做时，保留空表和带 review_id 的原票。[跨轮保留选择](skills/dance-reframe/references/compare.md#isolation)用 `python director.py audition carry run votes.json run2 draft.json`，只重评留空的组。不要照抄 A、B。beta.3 及更早的票没有标识，需要重新建包投票。 [两组镜头实操](examples/README.md#retakes)演示从建包到合并。
- [短段预览](examples/README.md#short)会核对两版画面时刻、解码及音频包，并生成 verification.json。这份报告只确认技术一致性，仍需看片判断取景。

**参与开发。** 编辑 `skills/dance-reframe/` 中的源码，命令行和 `python director.py test` 使用这份源码。Codex 使用当前项目的安装副本。修改后运行 `python director.py install --update`，再用 status 核对。verify 只校验原始发行文件，改动源码后摘要会不同。反馈问题时请附版本、平台、命令、预期、实际结果和最小合成样例，去掉个人路径和私人影像。

## 手动排镜与导出

```text
python director.py probe local/input.mp4
python director.py prepare local/input.mp4 work/take
```

`probe` 只需要 Python 和 ffprobe。若 `direct` 为 true 且已有适配本片的计划，可直接在原片上排镜，省去一次转码。此时后续命令要改用自己的原片和计划路径。没有计划时照常运行 prepare，probe 本身不写文件。第二行会生成 SDR 工作副本 `source.mp4`、检查报告 `report.json` 和**全景起步计划** `plan.json`。默认保留原尺寸。需要较小的等比监看时可加 `--width 960`，宽高需为偶数。高清交付前回到原尺寸工作副本，按比例换算键和标记后再查。

**导出前先设计镜头。** 编辑 `work/take/plan.json` 或交给 Skill 排镜。保留起点、时长和最后一个键的时间。每个键是 `[段内秒数, 倍率, 原图水平中心像素, 原图下边缘像素]`，原点在左上角。如果要保护动作，在和 `keys` 同级的 `checks` 数组里逐条添加标记。例如 `{"label":"两只手","t":2,"until":2.5,"rect":[310,90,540,330]}` 会逐帧核对这半秒内的标记区域。实际位置须从自己的原幅确定。详见[示例计划](examples/plan.json)和 `skills/dance-reframe/references/workflow.md`。

```text
python director.py review work/take/source.mp4 work/take/plan.json work/check --for-render --proof
python director.py render work/take/source.mp4 work/take/plan.json work/final
```

打开 `work/final/运镜.mp4`，以原速带声看预备、交接和收势。标记检查只覆盖已标出的范围。预检把不同帧拼成图，每张最多四行，左边原幅、右边计划取景。其他工具见 `python director.py --help` 和 `python director.py compare --help`。

## 能处理哪些素材

- 整片导出采用 MP4，单路逐行视频、一路 AAC、零起点、1/N 时钟、偶数宽高、无旋转或显示变换。支持可变帧间隔。直接导出需明确标记为 8 位有限范围 BT.709 4:2:0。
- `prepare` 可处理上述 SDR，以及明确标记为 10 位有限范围 BT.2020 非恒定亮度矩阵的 4:2:0 HLG 或 PQ。Dolby Vision 仅取第 8 族中兼容的基础层，舍弃动态元数据。**成片是 SDR**。初始映射按 1000 尼特峰值和 140 尼特参考亮度处理，转完要看肤色与高光。
- 仅当 8 位素材已核实为有限范围 BT.709 且缺少标签时，才可用 `prepare --assume-bt709` 补缺项。不能用它覆盖冲突标签或跳过 HDR 转换。未标逐行时需预处理核对实际帧。
- 整片核对每帧时刻、末帧时长、像素比例、AAC 包内容与时刻、实际播放终点及全段解码。封装器可能对最后一个声包中超出可播放终点的填充时长有不同记法。短段试镜会重新编码截取的音频。

## 许可与依赖

[MIT 许可](LICENSE)覆盖本包原创代码、文档和合成示例。单独分发 Skill 时请一并附上根目录的 LICENSE。自备素材和外部软件各有自己的授权范围。包内不含 Python 安装包、模型权重或 FFmpeg 二进制文件。依赖见 [PyAV](https://pyav.org/)、[OpenCV](https://pypi.org/project/opencv-python-headless/)、[NumPy](https://numpy.org/)、[SciPy](https://scipy.org/) 和 [FFmpeg 许可说明](https://ffmpeg.org/legal.html)。
