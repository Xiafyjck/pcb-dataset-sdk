#!/usr/bin/env python3
"""Replay the captured SDK commands/output and display the real saved PNGs.

This creates an execution-log replay, not a screen recording. Commands and
outputs come verbatim from demo-session.json. Code/output reveal timing is
editorial; measured execution durations are always shown. Actual waiting is
retained for load/export. The local cache was already populated.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import textwrap

from PIL import Image, ImageDraw, ImageFont, ImageOps

W, H, FPS = 1600, 900, 24
BG, PANEL = "#0C111A", "#111A27"
FG, MUTED, CYAN, GREEN = "#F0F4F8", "#A5B3C5", "#7ED9F2", "#9DF3BC"
SEGMENTS = [
    ("load", 12), ("relations", 8), ("attributes", 12), ("save_images", 8),
    ("compare", 14), ("added", 14), ("export", 10), ("jsonl", 12), ("jsonl_paths", 10),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--font", type=Path, required=True)
    ap.add_argument("--mono-font", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent)
    ap.add_argument("--stills-only", action="store_true")
    args = ap.parse_args()
    root = args.out
    log_path = root / "demo-session.json"
    log = json.loads(log_path.read_text())
    steps = {item["id"]: item for item in log["steps"]}
    if any(item["exit_code"] for item in steps.values()):
        raise ValueError("Cannot present a failed capture as a successful demo")
    for item in log["images"]:
        if hashlib.sha256((root / item["path"]).read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Captured image changed")
    total = sum(duration for _, duration in SEGMENTS)

    @lru_cache(maxsize=None)
    def font(size, mono=False):
        return ImageFont.truetype(str(args.mono_font if mono else args.font), size)

    def text(d, xy, value, size=26, color=FG, mono=False, anchor="lt"):
        d.text(xy, value, font=font(size, mono), fill=color, anchor=anchor)

    def base(title, elapsed=None):
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        text(d, (38, 22), "PCB Dataset SDK  /  实际操作演示", 26, FG)
        text(d, (W - 38, 25), "真实日志回放 · 非屏幕录制 · 已有缓存", 21, MUTED, anchor="rt")
        d.line((38, 69, W - 38, 69), fill="#304152", width=2)
        text(d, (40, 87), title, 28, GREEN)
        if elapsed is not None:
            text(d, (W - 40, 91), f"本次真实耗时 {elapsed:.3f} s", 23, MUTED, anchor="rt")
        text(d, (40, 859), "样例：量子存储 硬盘盒  ·  来源账号 bruceyuchiqing  ·  CC BY-NC-SA 4.0", 19, MUTED)
        return im, d

    def wrap_line(value, width=88):
        if not value:
            return [""]
        return textwrap.wrap(value, width=width, break_long_words=True, break_on_hyphens=False,
                             replace_whitespace=False, drop_whitespace=False)

    def terminal(step_id, t, duration):
        step = steps[step_id]
        im, d = base(step["title"], step["elapsed_seconds"])
        d.rounded_rectangle((36, 135, W - 36, 834), radius=14, fill=PANEL, outline="#2B3A4C", width=2)
        code_lines = []
        for i, line in enumerate(step["code"].splitlines()):
            prompt = "$ " if step["command_kind"] == "shell" and i == 0 else ">>> " if i == 0 else "... "
            code_lines += [(chunk, CYAN) for chunk in wrap_line(prompt + line)]
        output_lines = [(chunk, FG) for line in step["output"].splitlines() for chunk in wrap_line(line)]
        reveal_end = min(3.0, duration * 0.26)
        ready_at = reveal_end + (step["elapsed_seconds"] if step_id in ("load", "export") else 0.25)
        ready_at = min(ready_at, duration - 1.0)
        if t < reveal_end:
            count = max(1, int(len(code_lines) * (t / reveal_end)) + 1)
            visible = code_lines[:count]
        elif t < ready_at:
            visible = code_lines + [("", MUTED), ("[running; existing verified cache]", MUTED)]
        else:
            # Present real outputs, with scrolling only when the real transcript
            # exceeds the viewport. No fabricated progress/download messages.
            reveal = min(1.0, (t - ready_at) / 0.9)
            count = max(1, int(len(output_lines) * reveal) + 1)
            visible = code_lines + [("", MUTED)] + output_lines[:count]
            if count >= len(output_lines):
                visible += [("", MUTED), (f"[exit 0 | measured {step['elapsed_seconds']:.3f} s]", GREEN)]
        visible = visible[-18:]
        for n, (line, color) in enumerate(visible):
            text(d, (61, 158 + 36 * n), line, 28, color, True)
        return im

    @lru_cache(maxsize=None)
    def saved(name):
        return Image.open(root / "demo-images" / name).convert("RGB")

    def put_image(im, d, name, box, label):
        x0, y0, x1, y1 = box
        d.rectangle(box, fill="#1A2634", outline="#3A4B60", width=2)
        text(d, (x0 + 12, y0 + 11), label, 22, CYAN)
        inner = (x0 + 8, y0 + 47, x1 - 8, y1 - 8)
        pic = ImageOps.contain(saved(name), (inner[2] - inner[0], inner[3] - inner[1]), Image.Resampling.LANCZOS)
        im.paste(pic, (int((inner[0] + inner[2] - pic.width) / 2), int((inner[1] + inner[3] - pic.height) / 2)))

    def comparison(t):
        if t < 4:
            im, d = base("首个版本对：前状态 1 原理图 / 1 PCB  ->  后状态 5 原理图 / 3 PCB")
            # A short state-level overview; these are not claimed to be aligned
            # document pairs. The document names are retained in each caption.
            put_image(im, d, "before-schematic.png", (36, 137, 782, 467), "before / 原理图 P1（初始页）")
            put_image(im, d, "after-schematic.png", (818, 137, 1564, 467), "after / 原理图 822_1")
            put_image(im, d, "before-pcb.png", (36, 485, 782, 814), "before / PCB1（初始空板）")
            put_image(im, d, "after-pcb.png", (818, 485, 1564, 814), "after / PCB6")
            text(d, (800, 825), "每端展示首份文档；工程状态对比，不按数组下标声称同一文档对齐。", 18, MUTED, anchor="mt")
        elif t < 9:
            im, d = base("打开 image.save 的真实输出：images/after-schematic.png")
            put_image(im, d, "after-schematic.png", (36, 137, 1564, 829), "822_1  ·  1600 × 1174  ·  官方 EDA 图像，等比显示")
        else:
            im, d = base("打开 image.save 的真实输出：images/after-pcb.png")
            put_image(im, d, "after-pcb.png", (36, 137, 1564, 829), "PCB6  ·  737 × 608  ·  官方 EDA 图像，等比显示")
        return im

    def added(t):
        if t < 5:
            return terminal("added", t, 5)
        if t < 9.5:
            im, d = base("最后一个版本对：新增原理图  c33509da30b35caa / P1")
            put_image(im, d, "added-schematic.png", (36, 137, 1564, 829), "schematics 5 -> 6  ·  images/added-schematic.png  ·  1600 × 983")
        else:
            im, d = base("最后一个版本对：新增 PCB  2fc268733bf8871c / PCB1_5")
            put_image(im, d, "added-pcb.png", (36, 137, 1564, 829), "pcbs 3 -> 4  ·  images/added-pcb.png  ·  737 × 608")
        return im

    def render(name, t, duration, absolute):
        im = comparison(t) if name == "compare" else added(t) if name == "added" else terminal(name, t, duration)
        d = ImageDraw.Draw(im)
        d.rectangle((0, 892, int(W * absolute / total), 899), fill=GREEN)
        text(d, (W - 40, 858), f"{int(absolute):02d}s / {total}s", 19, MUTED, True, "rt")
        return im

    # Poster includes the actual output and a real command, not an abstract title.
    poster, pd = base("实际操作：加载版本对 -> 保存原理图 / PCB -> 导出 JSONL")
    put_image(poster, pd, "added-schematic.png", (36, 137, 1000, 752), "SDK 返回的真实原理图 / P1")
    put_image(poster, pd, "after-pcb.png", (1020, 137, 1564, 752), "SDK 返回的真实 PCB / PCB6")
    pd.rectangle((36, 766, 1564, 837), fill=PANEL)
    text(pd, (60, 788), 'load_dataset("preview", identity=os.environ["PCB_DATASET_KEY"])', 28, GREEN, True)
    poster.resize((1280, 720), Image.Resampling.LANCZOS).quantize(
        colors=192, method=Image.Quantize.MEDIANCUT
    ).save(root / "intro-poster.png", optimize=True)

    samples = [("load", 10), ("relations", 7), ("attributes", 10), ("save_images", 6),
               ("compare", 2), ("compare", 6), ("compare", 12), ("added", 7),
               ("added", 12), ("export", 9), ("jsonl", 10), ("jsonl_paths", 9)]
    contact = Image.new("RGB", (1599, 1200), BG)
    starts = {}; current = 0
    for name, duration in SEGMENTS:
        starts[name] = current; current += duration
    for i, (name, t) in enumerate(samples):
        duration = dict(SEGMENTS)[name]
        image = render(name, t, duration, starts[name] + t)
        contact.paste(image.resize((533, 300), Image.Resampling.LANCZOS), ((i % 3) * 533, (i // 3) * 300))
    contact.save(root / "intro-contact-sheet.jpg", quality=91)
    timeline = []
    captions = []
    start = 0
    def stamp(sec):
        return f"00:{int(sec)//60:02d}:{int(sec)%60:02d},000"
    for i, (name, duration) in enumerate(SEGMENTS):
        subtitle = ("查看 SDK 保存的前后状态图像，随后分别放大原理图与 PCB。" if name == "compare"
                    else "通过文档 ID 找到真正新增的原理图与 PCB，并打开它们。" if name == "added"
                    else steps[name]["title"] + f"；本次实际耗时 {steps[name]['elapsed_seconds']:.3f} 秒。")
        timeline.append({"start_seconds": start, "end_seconds": start + duration,
                         "capture_step": name, "subtitle": subtitle,
                         "editing": "Code/output revealed for readability; load/export waiting retained; no fabricated output"})
        captions.append(f"{i+1}\n{stamp(start)} --> {stamp(start+duration)}\n{subtitle}\n")
        start += duration
    (root / "intro-timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n")
    (root / "intro.zh-CN.srt").write_text("\n".join(captions))
    if args.stills_only:
        print("Stills, poster and timeline ready")
        return
    video = root / "pcb-dataset-intro.zh-CN.mp4"
    command = [shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
               "-an", "-c:v", "libx264", "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
               "-preset", "medium", "-crf", "21", "-movflags", "+faststart",
               "-metadata", "title=PCB Dataset SDK — 实际操作演示",
               "-metadata", "comment=Real execution log replay and SDK-saved images; not a screen recording. CC BY-NC-SA 4.0.",
               str(video)]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE)
    start = 0
    try:
        for name, duration in SEGMENTS:
            for frame in range(duration * FPS):
                t = frame / FPS
                proc.stdin.write(render(name, t, duration, start + t).tobytes())
            start += duration
            print(f"{name}: rendered through {start}s", flush=True)
    finally:
        proc.stdin.close()
    if proc.wait():
        raise RuntimeError("ffmpeg failed")
    info = {"file": video.name, "sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
            "bytes": video.stat().st_size, "duration_seconds": total, "fps": FPS, "dimensions": [W, H],
            "capture_log_sha256": hashlib.sha256(log_path.read_bytes()).hexdigest(),
            "mode": "Actual execution log replay with real SDK output PNGs; not a screen recording",
            "contains_actual_preview_designs": True, "contains_keys": False,
            "font_files": [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in (args.font, args.mono_font)]}
    (root / "intro-build.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
