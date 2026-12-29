# One shot, three changes of focus · 一镜中的三次焦点交接

[English guide](../README.md) · [中文说明](../README.zh-CN.md) · [Source](source.mp4) · [Plan](plan.json) · [Comparison](comparison.mp4)

Five original figures on a hand-drawn digital stage, 960 × 540, 24 fps, 12 seconds. The AAC track contains silence. The left view is the uncropped source. The right view uses an actual render and the zoom recorded in its trajectory file. Each side of the comparison is scaled to 800 × 450 for presentation.

五位舞者和舞台由程序绘制。左边为原幅，右边读取实际成片和逐帧轨迹。对照版两侧各为 800 × 450。原幅为 960 × 540，每秒 24 帧，全长 12 秒，音轨静音。

| Time / 秒 | Watch for | 看哪里 |
| --- | --- | --- |
| 0–1.14 | Hold the opening fan so the center is clear. | 先看扇形站位和中间的人。 |
| 1.14–3.77 | Push into the lead’s step, hold the landing and let the line return. | 顺着独舞的踏步推近，等落脚后放开，让两翼重新入画。 |
| 3.77–6.31 | Establish the line, then stay with the right pair through palm contact and the outward point. | 从一排里选出右边两人，拍清碰手和随后的向外伸臂。 |
| 6.31–8.41 | Pass through the group, catch the left pair’s answer and open for the shared dip. | 经全队交给左边，看到两人回应后及时拉回五人下蹲。 |
| 8.41–12 | Keep the kick wide, then tighten gently as the V forms after 10.25 s. | 踢腿留全宽，10.25 秒后随着 V 字队形收拢。 |

## Try an edit · 自己改一处

After setup, run these commands from the release root in a fresh directory. The prepared plan holds the entire stage. Compare it with the edited plan, watch the same action twice and decide where the framing becomes more readable. The blind clips contain a silent audio track. Only `work/pair/看片/` is for authorized viewers. Keep `work/pair/揭晓/核对.json` private. It contains the mapping and absolute file paths. The clip labels hide the plan names, while faces and sound remain visible or audible.

在解压根目录完成 setup 后执行。新工作副本的计划全程保持全景。对照另一份移动计划，先在匿名片段里看同一句动作，再揭晓哪个方案更容易看清两人回应。使用全新的输出目录。只有 `work/pair/看片/` 适合交给获授权的评审。`work/pair/揭晓/核对.json` 含方案对应关系和本机绝对路径，请勿随片发送。匿名只隐藏版本，不能遮挡人脸或消除原声。

```text
python director.py prepare examples/source.mp4 work/wide
python director.py compare examples/source.mp4 work/pair examples/plan.json work/wide/plan.json --window 3.9 8.9
```

Try delaying the push toward the right pair by changing the key at 5.16 seconds to 5.45 in a **copy** of [plan.json](plan.json). Re-run review and compare both versions. Keep the hand contact visible. A changed file inside examples will cause the release checksum check to fail.

在 [plan.json](plan.json) 的副本里把 5.16 秒这个键移到 5.45 秒，预检后再比较两版。接触的双手还能一眼看见吗？保留 examples 里的原版，修改原文件会改变校验值。

<a id="roll"></a>
## Compare the knee lift · 提膝时要不要转动画面

Run from the release root after setup. [roll.json](roll.json) changes only the angle. Both takes follow the same zoom and pan in [plan.json](plan.json).

在发布包根目录完成 setup 后运行。[候选文件](roll.json)只改角度，推近和横移沿用[原计划](plan.json)。

```text
python director.py audition check examples/source.mp4 examples/plan.json examples/roll.json work/lift
python director.py audition build examples/source.mp4 examples/plan.json examples/roll.json work/lift
```

Play both clips in `work/lift/blind/01/` before checking the stills. Which take makes the knee lift feel sharper? Can you still read the supporting foot as the dancer settles? Labels are randomized. One take stays level. The other briefly turns against the lift, reaches 4° clockwise at 2 seconds and settles by 2.417 seconds. The built-in `demo` still uses the level plan.

先看 `work/lift/blind/01/` 里的两支匿名短片，再对照同刻图。哪一版提膝更有力？落脚时能否看清支撑脚？代号随机分配。一版保持水平，另一版先轻微反向预备，第 2 秒顺时针转到 4°，到 2.417 秒回平。内置 `demo` 仍使用水平方案。

<a id="short"></a>
## Preview a short excerpt · 试剪一小段

```text
python director.py preview examples/source.mp4 examples/short.json work/short
```

[short.json](short.json) starts at 4 s in the source. Its keys and checks start counting from the beginning of the excerpt. At 24 fps the two files in `work/short` each have 60 frames. Compare the right pair's hands in 原幅.mp4 and 运镜.mp4. The timing and audio checks are in verification.json. To keep the original timestamps for a whole take, use `render` with [plan.json](plan.json).

[短段计划](short.json)从原片第 4 秒截取 2.5 秒，关键帧和检查时刻都相对片头从零起算。这里每秒 24 帧，`work/short` 里的原幅和运镜各 60 帧。对照两版，看右侧两人的手是否更容易看清。帧时刻和音频检查见 verification.json。整片保留原时钟用 `render` 和[整片计划](plan.json)。

<a id="retakes"></a>
## Keep a choice through a retake · 重做一句，保留其他选择

The single-window `compare` above produces a viewing sheet (复审.csv). Use `audition build` for a multi-group ballot. Here, [the first set](choices.json) compares the solo and the left pair against a wide shot. [The retake](retake.json) changes only the second comparison.

上面的 `compare` 用于单窗看片，生成复审表。要按票合并多组镜头，请从这里的 `audition build` 开始。[首轮](choices.json)把独舞和左侧双人分别与全景比较。[重做](retake.json)只替换第二组的备选。

```text
python director.py audition build examples/source.mp4 examples/plan.json examples/choices.json work/run1
```

1. Share only `work/run1/blind` with an authorized viewer. Keep `private` with the editor. Copy `blind/ballot.json` to `work/votes1.json`. Keep each `review_id`. For group 01, set `choice` to the preferred letter. For this exercise set 02 to `NONE`. Fill in `reason`, `cost` and `viewing` for each.
2. Build the retake, then transfer the unchanged choices. Use both full run directories.

1. 只将 `work/run1/blind` 交给获授权的评审，主剪保管 `private`。将 `blind/ballot.json` 复制为 `work/votes1.json`，保留每组的 `review_id`。01 的 `choice` 填喜欢的代号，练习时 02 填 `NONE`。逐组填写 `reason`、`cost`、`viewing`，说明理由、代价与观看方式。
2. 重做后，用两次的完整目录核对并保留未变的选择。

```text
python director.py audition build examples/source.mp4 examples/plan.json examples/retake.json work/run2
python director.py audition carry work/run1 work/votes1.json work/run2 work/draft.json
```

Keep the draft private. Labels can change. `choice` names the current clip, `notes_from` identifies the original vote behind the unchanged comments. Never paste an old letter into a fresh ballot. To revise an accepted choice, replace its whole row with a fresh review. Have a fresh reviewer fill blank groups on a copy of the new ballot. Save a copy of the draft as `work/approved.json`, replacing each pending row with the complete reviewed row including its ID. Merge and watch the handoffs.

主剪留存草稿。代号可能改变，`choice` 对应本轮画面，原评语中的代号见 `notes_from`。不要把旧字母抄进新表。改变已选镜头时，使用重新评过的完整行。只把新匿名包交给新评审，在新空表的副本里评待选组。复制草稿为 `work/approved.json`，用新票中含标识的完整行补齐待选组。合并后连着看交接。

```text
python director.py audition merge examples/source.mp4 work/run2 work/approved.json work/final.json
python director.py render examples/source.mp4 work/final.json work/final
```

## Rebuild · 重新生成

Run `python director.py demo` first. These optional commands use the packages installed by setup. On macOS or Linux use `.venv/bin/python` instead of `.venv/Scripts/python.exe`. Ensure FFmpeg is on PATH. Add `--no-webp` to the second command if the build lacks libwebp_anim.

先运行 `python director.py demo`。下面的可选命令用于重新生成原幅和左右对照。确保 ffmpeg 在 PATH 中，缺少 libwebp_anim 时可给第二行加 `--no-webp`。比较视频时以帧和时钟为准，编码器版本可能导致文件字节不同。

```text
.venv/Scripts/python.exe examples/generate.py local-source.mp4
.venv/Scripts/python.exe examples/make_preview.py demo-output/render work/rebuilt
```

[generate.py](generate.py) draws each pose from geometry. [make_preview.py](make_preview.py) pairs the bundled original with the demo render. Encoder versions may change file bytes. The example code, fictional figures, stage, motion and plan are included under the [project license](../LICENSE).
