#!/usr/bin/env python3
"""Build the public, synthetic PCB Dataset SDK explainer. No dataset access.

Requires Pillow and ffmpeg; fonts are supplied explicitly (see README.md).
Writes a 70-second H.264 MP4, poster, subtitles and inspection contact sheet.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1280, 720, 24
BG = "#0B1220"
PANEL = "#121F31"
LINE = "#273A50"
FG = "#F2F6FA"
MUTED = "#A5B8CD"
GREEN = "#94F3BF"
CYAN = "#75D5EF"
AMBER = "#FFD28A"

SCENES = [
    (7, "工程状态转换", "面向模型研究者：学习完整工程从前状态到后状态的变化。"),
    (9, "明确的版本关系", "按原始 parent 配对保存快照，不把保存历史当作逐步操作指令。"),
    (11, "一次加载，按需取用", "先安装 Python SDK，再用本地密钥加载固定预览。"),
    (10, "同一接口，两种设计模态", "原理图可以有多页，PCB 可以有多块；每份文档都有文件、数据与图像接口。"),
    (9, "图像来自官方 EDA", "固定预览已覆盖 28 份文档；严格模式下，缺图版本对会被排除并记录原因。"),
    (10, "导出可训练的版本对", "一行 JSONL 对应一个前后状态对；模型侧自行选择编码、图像处理和组批。"),
    (8, "资源怎样拿到", "SDK 公开，内容加密存放；向维护者私下领取一次密钥，无需资格审核。"),
    (6, "从固定预览开始", "先运行 preview，再连接你的训练流程。完整用法与数据入口见 README。"),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--font", type=Path, required=True, help="Noto Sans CJK SC Regular OTF")
    ap.add_argument("--mono-font", type=Path, required=True, help="JetBrains Mono Regular TTF")
    ap.add_argument("--out", type=Path, default=Path(__file__).parent)
    ap.add_argument("--stills-only", action="store_true")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for font in (args.font, args.mono_font):
        if not font.is_file():
            ap.error(f"Font not found: {font}")

    @lru_cache(maxsize=None)
    def font(size=28, mono=False):
        return ImageFont.truetype(str(args.mono_font if mono else args.font), size)

    def txt(d, xy, value, size=28, color=FG, mono=False, anchor="lt"):
        d.text(xy, value, font=font(size, mono), fill=color, anchor=anchor,
               spacing=12, stroke_width=0)

    def card(d, box, color=PANEL, border=LINE, radius=18):
        d.rounded_rectangle(box, radius=radius, fill=color, outline=border, width=2)

    def pill(d, xy, label, color=GREEN, size=21):
        tw = d.textlength(label, font=font(size))
        card(d, (xy[0], xy[1], xy[0] + tw + 30, xy[1] + 39), border=color, radius=19)
        txt(d, (xy[0] + 15, xy[1] + 7), label, size, color)

    def lines(d, xy, values, size=25, leading=44, mono=False, colors=None):
        for i, value in enumerate(values):
            txt(d, (xy[0], xy[1] + i * leading), value, size,
                colors[i] if colors else FG, mono)

    def canvas(index):
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        for x in range(0, W, 48):
            d.line((x, 0, x, 604), fill="#0F1A29", width=1)
        for y in range(0, 604, 48):
            d.line((0, y, W, y), fill="#0F1A29", width=1)
        d.line((64, 112, 1216, 112), fill=LINE, width=1)
        txt(d, (64, 42), "PCB DATASET SDK", 23, GREEN, True)
        txt(d, (1216, 46), f"{index + 1:02d} / 08", 20, MUTED, True, "rt")
        txt(d, (64, 137), SCENES[index][1], 39)
        # An explicit notice avoids presenting synthetic diagrams as rendered designs.
        txt(d, (64, 590), "API / 流程示意 · 非真实设计画面", 18, MUTED)
        d.rectangle((0, 626, W, H), fill="#080F1B")
        caption = SCENES[index][2]
        caption_font = 25
        while d.textlength(caption, font=font(caption_font)) > W - 100:
            caption_font -= 1
        txt(d, (W / 2, 650), caption, caption_font, FG, anchor="mt")
        return im, d

    scenes = []
    for idx in range(len(SCENES)):
        im, d = canvas(idx)
        if idx == 0:
            txt(d, (64, 222), "把设计历史", 66)
            txt(d, (64, 306), "变成训练样本", 66, GREEN)
            txt(d, (68, 421), "(原理图, PCB)  ->  (原理图, PCB)", 28, MUTED)
            pill(d, (68, 490), "Python SDK")
            pill(d, (252, 490), "明确父子关系", CYAN)
            card(d, (764, 219, 1216, 554))
            lines(d, (797, 256), ["before", "+-- schematics[]", "`-- pcbs[]", "        |", "        v", "after"],
                  size=27, leading=44, mono=True,
                  colors=[CYAN, FG, FG, MUTED, GREEN, GREEN])
        elif idx == 1:
            xs = [64, 370, 676, 982]
            for n, x in enumerate(xs):
                card(d, (x, 235, x + 234, 350), border=CYAN if n == 0 else GREEN)
                txt(d, (x + 117, 253), f"v{n + 1}", 38, anchor="mt", mono=True)
                txt(d, (x + 117, 306), "保存快照", 23, MUTED, anchor="mt")
                if n < 3:
                    txt(d, (x + 244, 273), "-->", 28, GREEN, True)
            card(d, (64, 392, 1216, 555))
            txt(d, (94, 418), "固定预览", 25, CYAN)
            txt(d, (310, 408), "1 个工程   /   4 个版本   /   3 个版本对", 34)
            txt(d, (310, 477), "v1 -> v2     v2 -> v3     v3 -> v4", 27, GREEN, True)
        elif idx == 2:
            card(d, (64, 209, 1216, 570))
            pill(d, (90, 225), "Python 3.11+  ·  age  ·  本地密钥", CYAN, 18)
            lines(d, (96, 286), [
                "$ python -m pip install -e '.[training]'",
                "from pcbdata import load_dataset",
                'data = load_dataset("preview",',
                '                    identity="/path/to/key.txt")',
                "sample = next(iter(data))",
            ], size=27, leading=48, mono=True,
                colors=[MUTED, CYAN, FG, GREEN, FG])
        elif idx == 3:
            for x, name, color in [(64, "sample.before", CYAN), (654, "sample.after", GREEN)]:
                card(d, (x, 211, x + 562, 558), border=color)
                txt(d, (x + 30, 235), name, 30, color, True)
                lines(d, (x + 30, 295), [
                    "+-- schematics[]",
                    "|   `-- file / data / image",
                    "+-- pcbs[]",
                    "|   `-- file / data / image",
                    "`-- project_file",
                ], size=24, leading=44, mono=True)
            txt(d, (640, 570), "按文档 ID 和板关系对齐；不要直接按数组下标配对", 21, MUTED, anchor="mt")
        elif idx == 4:
            card(d, (64, 211, 532, 560), border=GREEN)
            txt(d, (98, 238), "固定预览 · 图像覆盖", 24, CYAN)
            txt(d, (98, 292), "28", 104, GREEN, True)
            txt(d, (288, 354), "份文档", 32)
            txt(d, (98, 436), "17 原理图   +   11 PCB", 28)
            txt(d, (98, 494), "跨 4 个保存版本统计", 23, MUTED)
            card(d, (562, 211, 1216, 560))
            lines(d, (596, 245), [
                "官方嘉立创 EDA 4.1.126",
                "绑定工程哈希、文档 ID 与渲染来源",
                "images=\"required\"",
                "图像齐全  ->  训练样本",
                "缺图 / 来源不符  ->  排除记录",
            ], size=26, leading=58,
                colors=[CYAN, FG, GREEN, FG, AMBER])
        elif idx == 5:
            card(d, (64, 211, 1216, 374))
            lines(d, (96, 235), [
                "pcbdata export-pairs --release preview \\",
                "  --identity /path/to/key.txt \\",
                "  --out ./training-preview",
            ], size=27, leading=42, mono=True, colors=[CYAN, GREEN, FG])
            card(d, (64, 396, 620, 560))
            lines(d, (94, 418), ["samples.jsonl  +  assets", "exclusions.jsonl", "build.json"],
                  size=25, leading=43, mono=True, colors=[GREEN, AMBER, MUTED])
            txt(d, (684, 419), "before  ->  模型输入", 31, CYAN)
            txt(d, (684, 476), "after   ->  监督目标", 31, GREEN)
            txt(d, (684, 528), "按工程划分 train / validation / test", 22, MUTED)
        elif idx == 6:
            card(d, (64, 216, 610, 557))
            txt(d, (96, 246), "公开资源", 29, CYAN)
            lines(d, (96, 305), ["GitHub        SDK / README", "ModelScope    密文 / manifest"],
                  size=26, leading=56)
            txt(d, (96, 444), "解密密钥", 29, GREEN)
            txt(d, (96, 496), "无资格审核，私下领取一次", 27)
            card(d, (642, 216, 1216, 557), border=GREEN)
            txt(d, (677, 247), "研究者本机", 29, GREEN)
            lines(d, (677, 311), ["密文 + 本地密钥", "        |", "        v", "SDK 解密、校验、读取"],
                  size=29, leading=50, colors=[FG, MUTED, GREEN, FG])
        elif idx == 7:
            txt(d, (64, 237), "先跑通 preview", 64, GREEN)
            txt(d, (64, 328), "再连接你的训练流程", 55)
            pill(d, (68, 433), "3 个明确版本对")
            pill(d, (303, 433), "原理图 + PCB", CYAN)
            pill(d, (525, 433), "file / data / image", CYAN)
            txt(d, (68, 503), "github.com/Xiafyjck/pcb-dataset-sdk", 30, FG, True)
            txt(d, (68, 553), "本片介绍固定预览；不表示全量数据或全量图像已完成。", 21, MUTED)
        scenes.append(im)

    # The poster intentionally shares the established typography and shows the
    # central promise without any decrypted or synthetic circuit imagery.
    poster = scenes[0].copy()
    pd = ImageDraw.Draw(poster)
    pd.rectangle((0, 626, W, H), fill="#080F1B")
    pd.polygon([(562, 646), (562, 679), (591, 662)], fill=GREEN)
    txt(pd, (611, 647), "70 秒了解用法", 25)
    poster.save(args.out / "intro-poster.png", optimize=True)

    contact = Image.new("RGB", (1280, 1440), BG)
    for i, im in enumerate(scenes):
        contact.paste(im.resize((640, 360), Image.Resampling.LANCZOS), ((i % 2) * 640, (i // 2) * 360))
    contact.save(args.out / "intro-contact-sheet.jpg", quality=88)

    def stamp(seconds):
        return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d},000"

    elapsed = 0
    subtitles = []
    timeline = []
    for i, (duration, title, caption) in enumerate(SCENES):
        subtitles.append(f"{i + 1}\n{stamp(elapsed)} --> {stamp(elapsed + duration)}\n{caption}\n")
        timeline.append({"start_seconds": elapsed, "end_seconds": elapsed + duration,
                         "title": title, "subtitle": caption})
        elapsed += duration
    (args.out / "intro.zh-CN.srt").write_text("\n".join(subtitles), encoding="utf-8")
    (args.out / "intro-timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.stills_only:
        print("Wrote poster, contact sheet, timeline and subtitles.")
        return

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        ap.error("ffmpeg is required")
    video = args.out / "pcb-dataset-intro.zh-CN.mp4"
    command = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
               "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an",
               "-c:v", "libx264", "-profile:v", "high", "-level", "4.0",
               "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "22",
               "-movflags", "+faststart", "-metadata", "title=PCB Dataset SDK — 70 秒介绍",
               "-metadata", "comment=Generic API diagrams only; no design content or keys.", str(video)]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE)
    elapsed = 0
    try:
        for i, ((duration, _, _), scene) in enumerate(zip(SCENES, scenes)):
            for frame_idx in range(duration * FPS):
                frame = scene.copy()
                if i and frame_idx < 9:
                    frame = Image.blend(scenes[i - 1], scene, (frame_idx + 1) / 9)
                draw = ImageDraw.Draw(frame)
                pos = (elapsed + frame_idx / FPS) / 70
                draw.rectangle((0, 711, int(W * pos), 719), fill=GREEN)
                proc.stdin.write(frame.tobytes())
            elapsed += duration
            print(f"Rendered scene {i + 1}/{len(scenes)}", flush=True)
    finally:
        proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    data = video.read_bytes()
    info = {"file": video.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "duration_seconds": 70, "fps": FPS, "dimensions": [W, H],
            "contains_design_content": False, "contains_keys": False,
            "fonts": [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                      for p in (args.font, args.mono_font)]}
    (args.out / "intro-build.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
