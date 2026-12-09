#!/usr/bin/env python3
"""Из записи чистого полного показа (scripts/full_show.sh, SAVE=1) собирает:

  docs/backup/full-show.mp4                    — проектор и телефон добровольца рядом, весь показ;
  mobile/public/stage/backup/scene-N.mp4       — запасные кадры живых сцен 3–10 для клавиши B режиссёра.

Запасной кадр сцены — тот же кусок записи проектора, от входа в сцену до выхода из неё. Нужен ffmpeg.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def main() -> int:
    out = Path(sys.argv[1])
    res = json.loads((out / "result.json").read_text())
    if not res.get("clean"):
        print("✗ Показ не чистый — запись не сохраняю")
        return 1
    proj, phone = out / res["video"]["projector"], out / res["video"]["phone"]
    w, h = map(int, res["size"].split("x"))
    voff, poff, total = res["video_offset"], res["phone_offset"], res["total"]

    full = ROOT / "docs" / "backup" / ("full-show.mp4" if (w, h) == (1280, 720) else f"full-show-{w}x{h}.mp4")
    full.parent.mkdir(parents=True, exist_ok=True)
    ff("-ss", f"{voff:.2f}", "-t", f"{total + 2:.2f}", "-i", str(proj),
       "-ss", f"{poff:.2f}", "-t", f"{total + 2:.2f}", "-i", str(phone), "-filter_complex",
       f"[0:v]fps=25,scale=-2:720[s];[1:v]fps=25,scale=-2:720[p];[s][p]hstack=inputs=2:shortest=1,"
       "pad=ceil(iw/2)*2:720:0:0:color=0x0B1020[v]",
       "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "24", "-pix_fmt", "yuv420p",
       "-movflags", "+faststart", str(full))
    print(f"✓ {full.relative_to(ROOT)} — {total:.0f} с, {full.stat().st_size / 1048576:.1f} МБ")

    if (w, h) == (1280, 720):   # запасные кадры — в формате 16:9, окно проектора впишет их в любой экран
        clips = ROOT / "mobile" / "public" / "stage" / "backup"
        clips.mkdir(parents=True, exist_ok=True)
        for s in res["scenes"]:
            if not 3 <= s["n"] <= 10:
                continue
            clip = clips / f"scene-{s['n']}.mp4"
            ff("-ss", f"{voff + s['start']:.2f}", "-t", f"{s['end'] - s['start']:.2f}", "-i", str(proj),
               "-an", "-vf", "fps=25", "-c:v", "libx264", "-preset", "medium", "-crf", "26", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(clip))
            print(f"✓ {clip.relative_to(ROOT)} — {s['end'] - s['start']:.0f} с, {clip.stat().st_size / 1024:.0f} КБ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
