from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[2]
MOBILE = ROOT / "mobile"
SOURCE_HTML = ROOT / "design" / "sakura_orb_reference.html"
CAPTURE_SCRIPT = ROOT / "scripts" / "watch" / "capture_orb_frames.mjs"
FRAME_COUNT = 84
FRAME_DURATION_MS = 70
MAX_WEBP_BYTES = int(1.8 * 1024 * 1024)


def find_executable(name: str, candidates: tuple[Path, ...] = ()) -> str:
    executable = shutil.which(name)
    if executable:
        return executable
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError(f"Required executable '{name}' was not found")


def capture_frames(output_dir: Path) -> list[Image.Image]:
    node = find_executable("node")
    edge = find_executable(
        "msedge",
        (
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Microsoft"
            / "Edge"
            / "Application"
            / "msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Microsoft"
            / "Edge"
            / "Application"
            / "msedge.exe",
        ),
    )
    subprocess.run(
        [
            node,
            str(CAPTURE_SCRIPT),
            edge,
            str(SOURCE_HTML),
            str(output_dir),
            str(FRAME_COUNT),
            str(FRAME_DURATION_MS),
        ],
        check=True,
        cwd=ROOT,
    )
    paths = sorted(output_dir.glob("frame-*.png"))
    if len(paths) != FRAME_COUNT:
        raise RuntimeError(f"Expected {FRAME_COUNT} HTML-rendered frames, captured {len(paths)}")
    return [Image.open(path).convert("RGBA") for path in paths]


def save_animation(frames: list[Image.Image], path: Path) -> int:
    for quality in (78, 72, 66, 60, 54):
        frames[0].save(
            path,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=FRAME_DURATION_MS,
            loop=0,
            lossless=False,
            quality=quality,
            method=6,
        )
        size = path.stat().st_size
        if size <= MAX_WEBP_BYTES:
            return size
    raise RuntimeError(
        f"HTML-rendered animation exceeds the 2 MiB limit: {path.stat().st_size} bytes"
    )


def write_assets(frames: list[Image.Image], aod_image: Image.Image) -> list[Path]:
    watchface_res = MOBILE / "android" / "watchface" / "src" / "main" / "res"
    watchface_drawable = watchface_res / "drawable"
    watchface_nodpi = watchface_res / "drawable-nodpi"
    wear_drawable = MOBILE / "android" / "wear" / "src" / "main" / "res" / "drawable-nodpi"
    for directory in (watchface_drawable, watchface_nodpi, wear_drawable):
        directory.mkdir(parents=True, exist_ok=True)
    for stale_asset in (
        watchface_drawable / "sakura_orb_animated.webp",
        watchface_drawable / "sakura_orb_thumb.png",
    ):
        if stale_asset.is_file():
            stale_asset.unlink()

    animation_path = watchface_nodpi / "sakura_orb_animated.webp"
    animation_size = save_animation(frames, animation_path)
    wear_animation = wear_drawable / animation_path.name
    shutil.copyfile(animation_path, wear_animation)

    preview = frames[0].convert("RGB")
    preview_path = watchface_drawable / "preview.png"
    preview.save(preview_path, optimize=True)
    preview.save(watchface_drawable / "sakura_orb.png", optimize=True)

    thumb_path = watchface_nodpi / "sakura_orb_thumb.png"
    frames[0].resize((240, 240), Image.Resampling.LANCZOS).save(thumb_path, optimize=True)
    aod_path = watchface_nodpi / "sakura_orb_aod.png"
    aod_image.convert("RGB").save(aod_path, optimize=True)
    shutil.copyfile(aod_path, wear_drawable / aod_path.name)

    icon_crop = frames[0].crop((45, 45, 405, 405))
    icon_art = icon_crop.resize((380, 380), Image.Resampling.LANCZOS).convert("RGBA")
    alpha = icon_art.convert("L").point(lambda value: max(0, min(255, value * 4)))
    icon_art.putalpha(alpha)
    launcher_foreground = Image.new("RGBA", (432, 432), (0, 0, 0, 0))
    launcher_foreground.alpha_composite(
        icon_art,
        ((432 - icon_art.width) // 2, (432 - icon_art.height) // 2),
    )
    launcher = Image.new("RGBA", (432, 432), (0, 0, 0, 255))
    launcher.alpha_composite(launcher_foreground)

    for module_name in ("app", "wear", "watchface"):
        android_res = MOBILE / "android" / module_name / "src" / "main" / "res"
        anydpi_dir = android_res / "mipmap-anydpi-v26"
        anydpi_dir.mkdir(parents=True, exist_ok=True)
        adaptive_xml = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
            '    <background android:drawable="@mipmap/ic_launcher_background"/>\n'
            '    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n'
            '    <monochrome android:drawable="@mipmap/ic_launcher_monochrome"/>\n'
            '</adaptive-icon>\n'
        )
        (anydpi_dir / "ic_launcher.xml").write_text(adaptive_xml, encoding="utf-8")
        (anydpi_dir / "ic_launcher_round.xml").write_text(adaptive_xml, encoding="utf-8")
        for folder, density in (
            ("mipmap-mdpi", 48),
            ("mipmap-hdpi", 72),
            ("mipmap-xhdpi", 96),
            ("mipmap-xxhdpi", 144),
            ("mipmap-xxxhdpi", 192),
        ):
            mipmap = android_res / folder
            mipmap.mkdir(parents=True, exist_ok=True)
            icon = launcher.resize((density, density), Image.Resampling.LANCZOS)
            icon.save(mipmap / "ic_launcher.webp", "WEBP", lossless=True, quality=100)
            icon.save(mipmap / "ic_launcher_round.webp", "WEBP", lossless=True, quality=100)
            launcher_foreground.resize((density, density), Image.Resampling.LANCZOS).save(
                mipmap / "ic_launcher_foreground.webp", "WEBP", lossless=True, quality=100
            )
            Image.new("RGB", (density, density), (0, 0, 0)).save(
                mipmap / "ic_launcher_background.webp", "WEBP", lossless=True, quality=100
            )
            mask = launcher_foreground.getchannel("A").resize(
                (density, density), Image.Resampling.LANCZOS
            )
            monochrome = Image.new("RGBA", (density, density), (255, 255, 255, 0))
            monochrome.putalpha(mask)
            monochrome.save(mipmap / "ic_launcher_monochrome.webp", "WEBP", lossless=True, quality=100)

    source_assets = MOBILE / "assets" / "images"
    source_assets.mkdir(parents=True, exist_ok=True)
    launcher.resize((1024, 1024), Image.Resampling.LANCZOS).save(
        source_assets / "icon.png", optimize=True
    )
    launcher_foreground.resize((1024, 1024), Image.Resampling.LANCZOS).save(
        source_assets / "android-icon-foreground.png", optimize=True
    )
    Image.new("RGBA", (1024, 1024), (0, 0, 0, 255)).save(
        source_assets / "android-icon-background.png", optimize=True
    )
    source_mask = launcher_foreground.getchannel("A").resize(
        (1024, 1024), Image.Resampling.LANCZOS
    )
    monochrome_source = Image.new("RGBA", (1024, 1024), (255, 255, 255, 0))
    monochrome_source.putalpha(source_mask)
    monochrome_source.save(source_assets / "android-icon-monochrome.png", optimize=True)
    launcher.resize((512, 512), Image.Resampling.LANCZOS).save(
        source_assets / "splash-icon.png", optimize=True
    )

    for module in ("wear", "watchface"):
        icon_dir = MOBILE / "android" / module / "src" / "main" / "res" / "drawable-nodpi"
        icon_dir.mkdir(parents=True, exist_ok=True)
        launcher.save(icon_dir / "ic_sakura_launcher.webp", "WEBP", lossless=True, quality=100)

    html_asset = MOBILE / "assets" / "sakura_orb_reference.html"
    shutil.copyfile(SOURCE_HTML, html_asset)
    return [animation_path, wear_animation, preview_path, thumb_path, aod_path, html_asset]


def main() -> None:
    if not SOURCE_HTML.is_file():
        raise FileNotFoundError(f"HTML render source not found: {SOURCE_HTML}")
    if not CAPTURE_SCRIPT.is_file():
        raise FileNotFoundError(f"Browser capture script not found: {CAPTURE_SCRIPT}")

    with tempfile.TemporaryDirectory(prefix="sakura-orb-frames-") as temp_dir:
        capture_dir = Path(temp_dir)
        frames = capture_frames(capture_dir)
        aod_path = capture_dir / "sakura_orb_aod.png"
        if not aod_path.is_file():
            raise RuntimeError("The HTML capture script did not create an AoD frame")
        aod_image = Image.open(aod_path).convert("RGBA")
        outputs = write_assets(frames, aod_image)

    animation_size = outputs[0].stat().st_size
    print(f"Captured {FRAME_COUNT} HTML frames; animated WebP is {animation_size} bytes")
    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
