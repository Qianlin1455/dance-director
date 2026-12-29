# Dance Director

[简体中文](README.zh-CN.md) · **0.1.0-beta.5** · Codex skill `$dance-reframe`

Turn a single wide shot of a group dance into a directed performance. A solo needs room for the landing. A gesture passed along a line needs both ends of the line. The camera can hold still while the choreography does the work.

![Original wide shot and the rendered camera move, side by side](examples/preview.webp)

[Watch the 12-second comparison](examples/comparison.mp4) · [Original shot](examples/source.mp4) · [Edit the camera plan](examples/plan.json) · [How the example was made](examples/README.md)

The five dancers, stage and motion were created for this example. The AAC track is silent. The example demonstrates framing and timing. It cannot demonstrate musical judgment.

## What's new in beta.5

- **Follow the action.** A director's cut can let background dancers leave the frame. Keep the lead's gestures and landing in view. Open up when the formation or a handoff carries the phrase. A full-group practice edit still prioritizes every dancer.
- **Time a camera roll.** Compare a level take with a rotation that follows a knee lift, then returns to level. The tools check the rotated corners and marked actions at the source pixel aspect ratio. [Try the same shot both ways](examples/README.md#roll).
- **Check the transition.** Two takes can start and end together but frame different gestures in between. Inspect the [middle of a move](skills/dance-reframe/references/compare.md#via) and the [next dancer's entrance](skills/dance-reframe/references/compare.md#handoff) before choosing.

## What makes the decisions?

The editor or an agent using the skill listens to the source, studies the formation and chooses the subject of each phrase. Local Python tools interpolate the crop, check marked gestures, make anonymous comparisons and render at the original presentation timestamps. They don't automatically identify a lead dancer or interpret the song. Digital zoom trades source detail for emphasis.

## First cut

Unpack the **whole release ZIP** into a new folder. Run these commands in the extracted folder containing `director.py` and `requirements.txt`. You need 64-bit [CPython](https://www.python.org/downloads/) 3.11–3.13 with venv and pip, plus [FFmpeg and ffprobe](https://ffmpeg.org/download.html) on PATH. Use a current build with libx264. HDR preparation also uses [zscale and tonemap](https://ffmpeg.org/ffmpeg-filters.html#tonemap-1). No GPU is required. Windows x64 with Python 3.12 is the tested configuration. macOS and Linux remain unverified. Substitute `python3` where needed.

```text
python director.py verify
python director.py setup
python director.py doctor
python director.py demo
```

Open `demo-output/render/运镜.mp4`. The other folders contain the review, crop path and same-frame comparisons against the decoded render. Expect **288 frames** and **10 marked intervals**. Use `python director.py demo demo-2` for another run. Existing output folders are protected.

- `verify` compares the unpacked files with SHA256SUMS. For a ZIP, compare its SHA-256 with the separately supplied checksum before unpacking. These checks detect changed bytes. They do not authenticate a publisher.
- `setup` creates a folder-local `.venv` and installs the [pinned packages](requirements.txt) with [pip hash checking](https://pip.pypa.io/en/stable/topics/secure-installs/) against published PyPI wheel digests. No activation, global install or administrator account is needed. Python and FFmpeg are separate prerequisites. If FFmpeg is outside PATH, set `DANCE_DIRECTOR_FFMPEG_DIR` to the folder containing both executables.
- Offline installation uses `python director.py setup --wheels PATH_TO_WHEELS`. Collect wheels on the same OS, architecture and Python version with `python -m pip download --only-binary=:all: -r requirements.txt -d PATH_TO_WHEELS`. If the online download times out, setup retries once. You can rerun it from the same folder.
- Setup ignores [pip configuration files](https://pip.pypa.io/en/stable/topics/configuration/) and installation redirects such as `PIP_TARGET`. To use a private package index, set `PIP_INDEX_URL` in your shell for online setup. Offline setup uses only the specified folder. Use a fresh extraction if moving the installation.
- Run `python director.py test` for the local regression suite. The synthetic HDR test also needs a **10-bit encoder** in FFmpeg's libx264 or it reports a skip. Playback checks are still up to the editor.

## Use the skill

Run `python director.py install` after setup, then open this folder in [Codex](https://learn.chatgpt.com/docs/build-skills). The copy lives in `.agents/skills/dance-reframe` for this project. A different existing skill is left alone. You can also use the tools without installing the skill.

> Use $dance-reframe to edit local/input.mp4. Keep the original audio. Get close enough to read the lead's response, then open up before the formation resolves. Compare two takes of the handoff and show the finished cut.

The detailed directing notes and the skill prompt are in Chinese. Keep personal media under `local/` and generated files under `work/`. The media commands read local files. An agent or external review service has its own data handling settings. Only share material you have permission to share, including sound. Review files may include paths and frames.

## Check and update

Run `python director.py --version` for the launcher version. Run `python director.py status` to compare the CLI source with the installed project skill. It exits with 0 for a match and 1 for a missing or different copy. The CLI works without an installed project skill.

- Prefer a fresh folder for a new release. Verify it, run setup and install again. Keep your previous folder, footage, ballots and plans.
- After updating the source in an existing checkout, run setup and status. Use `python director.py install --update` to back up and replace a known, unmodified project copy, including stock beta.3 and beta.4. The backup stays under .agents outside the active skills directory. For local edits or an unknown version, compare with a fresh install and keep your changes. Check status and reopen the project.
- For retakes, keep the original ballot template and each row’s review_id. Use `python director.py audition carry run votes.json run2 draft.json` to translate equivalent choices into the new labels. Review blank groups again. Copy each new decision with its review_id. Older unbound ballots require a fresh build and vote. Follow the [two-group example](examples/README.md#retakes) to build a ballot, revise one shot and merge the results.
- [Short previews](examples/README.md#short) check both decoded files, frame timing and shared audio packets before writing verification.json. Check the framing visually. Matching timestamps alone cannot establish which shot was rendered.

**Contributing.** Edit the source in `skills/dance-reframe/`. The CLI and `python director.py test` read that tree. Codex uses the installed project copy. Run `install --update` through the launcher and check `status` after changes. `verify` checks an untouched release, so an edited source file will differ. When reporting a problem, include the version, platform, command, expected and actual results, and a minimal synthetic input. Remove personal paths and private footage.

## Work on your own shot

```text
python director.py probe local/input.mp4
python director.py prepare local/input.mp4 work/take
```

`probe` needs only Python and ffprobe. If `direct` is true and you already have a plan for this input, you can skip the extra encode. Use the original path and your plan path in the review and render commands below. With no plan, still run prepare. The probe command creates no files. Otherwise use the second command for a compatible SDR copy. It writes `source.mp4`, `report.json` and a **full-frame starting plan**. By default it keeps the source dimensions. Add `--width 960` for a smaller proportional copy if both dimensions remain even. Use a full-resolution working copy and scale plan coordinates and checks before an HD export.

**Design the shot before rendering.** Edit `work/take/plan.json` or have the skill do it. Preserve the start, duration and final key time. Each key is `[seconds, zoom, horizontal_center_px, bottom_edge_px]` in source pixels, measured from the top left. For optional gesture checks, add a top-level `checks` array alongside `keys`. An item like `{"label":"both hands","t":2,"until":2.5,"rect":[310,90,540,330]}` protects a fixed rectangle on every displayed frame in that interval. Choose the actual positions from your own source. See the [worked plan](examples/plan.json) and `skills/dance-reframe/references/workflow.md`.

```text
python director.py review work/take/source.mp4 work/take/plan.json work/check --for-render --proof
python director.py render work/take/source.mp4 work/take/plan.json work/final
```

Open `work/final/运镜.mp4`. Watch the lead-in, handoff and landing at normal speed with sound. Review checks only cover marked regions. Each proof sheet shows up to four distinct times, with the original on the left and the planned view on the right. Use `python director.py --help` and `python director.py compare --help` for additional tools.

## Media boundaries

- Full render takes one progressive MP4 video track with even dimensions, one AAC track, zero starts, 1/N time bases, no display transform and explicit limited-range 8-bit BT.709 4:2:0. Variable frame intervals are supported. Check orientation and color first.
- `prepare` accepts that SDR input and tagged limited-range 10-bit BT.2020 non-constant luminance 4:2:0 HLG or PQ. For Dolby Vision it uses only a compatible profile 8 base layer. The output is **SDR**. Dynamic metadata is discarded. Inspect skin tones and highlights. The initial tone map assumes a 1,000-nit peak and a 140-nit reference.
- Only use `prepare --assume-bt709` for verified limited-range 8-bit BT.709 with missing tags. It won't override conflicting tags or turn HDR into SDR by relabeling. Unknown field order requires preparation to check actual frames.
- Full rendering checks every video timestamp, last-frame duration, sample aspect ratio, AAC bytes, timing, playback endpoint and full decode. Padding beyond the last playable AAC sample can be described differently by muxers. Short previews re-encode the excerpt's audio.

## License and credits

[MIT](LICENSE) covers the original code, documentation and synthetic example in this release. Include the top-level LICENSE when redistributing the skill on its own. Your footage and external dependencies retain their own terms. The ZIP contains no Python wheels, model weights or FFmpeg binaries. See [PyAV](https://pyav.org/), [OpenCV](https://pypi.org/project/opencv-python-headless/), [NumPy](https://numpy.org/), [SciPy](https://scipy.org/) and [FFmpeg licensing](https://ffmpeg.org/legal.html) for the tools used.
