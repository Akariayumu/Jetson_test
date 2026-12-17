from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


FDT_MAGIC = b"\xd0\x0d\xfe\xed"
EXTLINUX_PATH = Path("/boot/extlinux/extlinux.conf")
EXTLINUX_BACKUP_DIR = Path("/boot/extlinux/backups")
CUSTOM_DTB_DIR = Path("/boot/dtb/jetson-test")
CUSTOM_LABEL = "JetsonTestCustom"
BOARD_DTS_CACHE_DIR = Path("/opt/jetson-factory-dtb/board_dts")
BOARD_DTS_RAW_BASES = (
    "https://github.com/Akariayumu/board_dts/raw/master",
    "https://raw.githubusercontent.com/Akariayumu/board_dts/master",
    "https://raw.githubusercontent.com/Akariayumu/board_dts/main",
)

SKU_LABELS: dict[str, str] = {
    "p3767-0000": "Jetson Orin NX 16GB",
    "p3767-0001": "Jetson Orin NX 8GB",
    "p3767-0003": "Jetson Orin Nano 8GB (Production)",
    "p3767-0004": "Jetson Orin Nano 4GB",
    "p3767-0005": "Jetson Orin Nano 8GB (DevKit)",
}

PROFILE_LABELS: dict[str, str] = {
    "usb": "载板 USB 3.2 高速端口与 Type-C（保留蓝牙占用 UARTB）",
    "usb-uartb": "载板 USB 3.2 + UARTB（/dev/ttyTHS3）合并版",
}

# Exact mapping to https://github.com/Akariayumu/board_dts
# Key: (profile, jetpack_dir, sku) -> relative path inside board_dts repo
BOARD_DTS_CATALOG: dict[tuple[str, str, str], str] = {
    # USB 3.2 config — JetPack 5.1.4 (R35.6.0)
    ("usb", "jetpack-5.1.4", "p3767-0000"): "orin-nano-nx-usb-config/jetpack-5.1.4/kernel_tegra234-p3767-0000-p3768-0000-a0.dtb",
    ("usb", "jetpack-5.1.4", "p3767-0001"): "orin-nano-nx-usb-config/jetpack-5.1.4/kernel_tegra234-p3767-0001-p3768-0000-a0.dtb",
    ("usb", "jetpack-5.1.4", "p3767-0003"): "orin-nano-nx-usb-config/jetpack-5.1.4/kernel_tegra234-p3767-0003-p3768-0000-a0.dtb",
    ("usb", "jetpack-5.1.4", "p3767-0005"): "orin-nano-nx-usb-config/jetpack-5.1.4/kernel_tegra234-p3767-0003-p3768-0000-a0.dtb",
    ("usb", "jetpack-5.1.4", "p3767-0004"): "orin-nano-nx-usb-config/jetpack-5.1.4/kernel_tegra234-p3767-0004-p3768-0000-a0.dtb",
    # USB 3.2 config — JetPack 5.1.5 Super (R35.6.1)
    ("usb", "jetpack-5.1.5-super", "p3767-0000"): "orin-nano-nx-usb-config/jetpack-5.1.5-super/kernel_tegra234-p3767-0000-super-p3768-0000-a0.dtb",
    ("usb", "jetpack-5.1.5-super", "p3767-0001"): "orin-nano-nx-usb-config/jetpack-5.1.5-super/kernel_tegra234-p3767-0001-super-p3768-0000-a0.dtb",
    ("usb", "jetpack-5.1.5-super", "p3767-0003"): "orin-nano-nx-usb-config/jetpack-5.1.5-super/kernel_tegra234-p3767-0003-super-p3768-0000-a0.dtb",
    ("usb", "jetpack-5.1.5-super", "p3767-0004"): "orin-nano-nx-usb-config/jetpack-5.1.5-super/kernel_tegra234-p3767-0004-super-p3768-0000-a0.dtb",
    # USB 3.2 config — JetPack 6.2 (R36.4.x)
    ("usb", "jetpack-6.2", "p3767-0000"): "orin-nano-nx-usb-config/jetpack-6.2/orin_nx_16g.dtb",
    ("usb", "jetpack-6.2", "p3767-0001"): "orin-nano-nx-usb-config/jetpack-6.2/orin_nx_8g.dtb",
    ("usb", "jetpack-6.2", "p3767-0003"): "orin-nano-nx-usb-config/jetpack-6.2/orin_nano_8g.dtb",
    ("usb", "jetpack-6.2", "p3767-0004"): "orin-nano-nx-usb-config/jetpack-6.2/orin_nano_4g.dtb",
    # USB 3.2 config — JetPack 6.2.2+ (R36.5.x)
    ("usb", "jetpack-6.2.2", "p3767-0000"): "orin-nano-nx-usb-config/jetpack-6.2.2/orin_nx_16g.dtb",
    ("usb", "jetpack-6.2.2", "p3767-0001"): "orin-nano-nx-usb-config/jetpack-6.2.2/orin_nx_8g.dtb",
    ("usb", "jetpack-6.2.2", "p3767-0003"): "orin-nano-nx-usb-config/jetpack-6.2.2/orin_nano_8g.dtb",
    ("usb", "jetpack-6.2.2", "p3767-0004"): "orin-nano-nx-usb-config/jetpack-6.2.2/orin_nano_4g.dtb",
    # USB 3.2 config — JetPack 7.2 (R39.x)
    ("usb", "jetpack-7.2", "p3767-0000"): "orin-nano-nx-usb-config/jetpack-7.2/orin_nx_16g_jp7.dtb",
    ("usb", "jetpack-7.2", "p3767-0001"): "orin-nano-nx-usb-config/jetpack-7.2/orin_nx_8g_jp7.dtb",
    ("usb", "jetpack-7.2", "p3767-0003"): "orin-nano-nx-usb-config/jetpack-7.2/orin_nano_8g_jp7.dtb",
    ("usb", "jetpack-7.2", "p3767-0004"): "orin-nano-nx-usb-config/jetpack-7.2/orin_nano_4g_jp7.dtb",
    ("usb", "jetpack-7.2", "p3767-0005"): "orin-nano-nx-usb-config/jetpack-7.2/orin_nano_8gb.dtb",
    # USB 3.2 + UARTB merged config — JetPack 6.2 & 7.2
    ("usb-uartb", "jetpack-6.2", "p3767-0000"): "orin-nano-nx-usb-uartb-config/jetpack-6.2/orin_nx_16g_usb_uartb.dtb",
    ("usb-uartb", "jetpack-6.2", "p3767-0003"): "orin-nano-nx-usb-uartb-config/jetpack-6.2/orin_nano_8g_usb_uartb.dtb",
    ("usb-uartb", "jetpack-7.2", "p3767-0000"): "orin-nano-nx-usb-uartb-config/jetpack-7.2/orin_nx_16g_jp7_usb_uartb.dtb",
    ("usb-uartb", "jetpack-7.2", "p3767-0003"): "orin-nano-nx-usb-uartb-config/jetpack-7.2/orin_nano_8g_jp7_usb_uartb.dtb",
}


@dataclass
class BoardIdentity:
    model: str
    compatible: list[str]
    sku: str | None
    sku_label: str
    soc: str | None
    l4t_release: str
    jetpack_dir: str | None
    kernel_release: str


@dataclass
class BootEntry:
    label: str
    menu_label: str = ""
    linux: str = ""
    initrd: str = ""
    fdt: str = ""
    overlays: list[str] = field(default_factory=list)
    append: str = ""
    extra_lines: list[str] = field(default_factory=list)


@dataclass
class ExtlinuxConfig:
    default_label: str
    header_lines: list[str]
    entries: list[BootEntry]

    def get_entry(self, label: str) -> BootEntry | None:
        for entry in self.entries:
            if entry.label == label:
                return entry
        return None

    def active_entry(self) -> BootEntry | None:
        return self.get_entry(self.default_label) or (self.entries[0] if self.entries else None)


@dataclass
class ValidationReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dtb_compatible: list[str] = field(default_factory=list)
    has_symbols: bool = False
    overlay_merged: bool = False


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_compatible_list(path: Path = Path("/proc/device-tree/compatible")) -> list[str]:
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    return [part.decode("utf-8", errors="replace").strip() for part in raw.split(b"\x00") if part.strip()]


def _extract_sku(compatibles: list[str]) -> str | None:
    # Prefer standalone module token (e.g. nvidia,p3767-0000) before board+module pairs.
    for item in compatibles:
        if match := re.fullmatch(r"nvidia,(p\d{4}-\d{4})", item):
            return match.group(1)
    for item in compatibles:
        if match := re.search(r"\+(p\d{4}-\d{4})", item):
            return match.group(1)
    for item in compatibles:
        if match := re.search(r"(p\d{4}-\d{4})", item):
            return match.group(1)
    return None


def _extract_soc(compatibles: list[str]) -> str | None:
    for item in compatibles:
        if match := re.search(r"nvidia,(tegra\d{3})\b", item):
            return match.group(1)
    return None


def jetpack_dir_from_l4t(release_text: str) -> tuple[str, str | None]:
    """Map /etc/nv_tegra_release text to (l4t_str, board_dts jetpack folder)."""
    match = re.search(r"#\s*R(\d+).*?REVISION:\s*([0-9]+)(?:\.([0-9]+))?", release_text, re.I | re.S)
    if not match:
        return "", None
    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3) or 0)
    l4t = f"R{major}.{minor}.{patch}"
    if major == 39:
        return l4t, "jetpack-7.2"
    if major == 36:
        if minor >= 5:
            return l4t, "jetpack-6.2.2"
        if minor == 4:
            return l4t, "jetpack-6.2"
    if major == 35 and minor == 6:
        return l4t, ("jetpack-5.1.5-super" if patch >= 1 else "jetpack-5.1.4")
    return l4t, None


def detect_board_identity(
    *,
    model_path: Path = Path("/proc/device-tree/model"),
    compat_path: Path = Path("/proc/device-tree/compatible"),
    release_path: Path = Path("/etc/nv_tegra_release"),
) -> BoardIdentity:
    model = _read_text(model_path).replace("\x00", "") or "Unknown Jetson"
    compat = _read_compatible_list(compat_path)
    sku = _extract_sku(compat)
    soc = _extract_soc(compat)
    l4t, jp_dir = jetpack_dir_from_l4t(_read_text(release_path))
    return BoardIdentity(
        model=model,
        compatible=compat,
        sku=sku,
        sku_label=SKU_LABELS.get(sku or "", sku or "未知模组"),
        soc=soc,
        l4t_release=l4t or "未知",
        jetpack_dir=jp_dir,
        kernel_release=os.uname().release,
    )


def resolve_catalog_dtb(profile: str, identity: BoardIdentity) -> tuple[str | None, str]:
    """Look up the matching board_dts relative path for (profile, board identity)."""
    if profile not in PROFILE_LABELS:
        return None, f"未知配置类型: {profile!r}（可选: usb, usb-uartb）"
    if not identity.sku:
        return None, "无法从 /proc/device-tree/compatible 识别模组 SKU"
    if not identity.jetpack_dir:
        return None, f"当前 L4T 版本（{identity.l4t_release}）暂无对应的 board_dts 预置目录"
    rel = BOARD_DTS_CATALOG.get((profile, identity.jetpack_dir, identity.sku))
    if rel:
        return rel, ""
    return (
        None,
        f"board_dts 中暂未提供 ({profile}, {identity.jetpack_dir}, {identity.sku} / {identity.sku_label}) 的预置 DTB；"
        "可通过本地 --dtb-file 指定自定义 .dtb 文件。",
    )


def fetch_board_dts_file(
    rel_path: str,
    *,
    repo_dir: Path | None = None,
    cache_dir: Path = BOARD_DTS_CACHE_DIR,
    refresh: bool = False,
) -> tuple[Path | None, str]:
    """Resolve a board_dts DTB from local offline repo, local cache, or GitHub raw."""
    if repo_dir is not None:
        candidate = repo_dir.expanduser().resolve() / rel_path
        if candidate.is_file():
            return candidate, f"已从本地离线目录读取: {candidate}"
        return None, f"本地目录未找到目标 DTB: {candidate}"

    cached = cache_dir / rel_path
    if cached.is_file() and not refresh:
        return cached, f"已命中本地缓存: {cached}"

    cached.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cached.with_suffix(".dtb.download")
    errors: list[str] = []
    for base in BOARD_DTS_RAW_BASES:
        url = f"{base}/{rel_path}"
        try:
            proc = subprocess.run(
                [
                    "curl", "-fsSL", "--retry", "2", "--retry-delay", "1",
                    "--connect-timeout", "8", "--max-time", "25",
                    "-o", str(tmp_path), url,
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            if proc.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0:
                tmp_path.replace(cached)
                return cached, f"已从 GitHub board_dts 下载并缓存: {cached}"
            tmp_path.unlink(missing_ok=True)
            detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
            errors.append(f"{base}: {detail}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            tmp_path.unlink(missing_ok=True)
            errors.append(f"{base}: {exc}")
    return None, f"下载 board_dts 失败（{rel_path}）: {'; '.join(errors)}"


def parse_extlinux(text: str) -> ExtlinuxConfig:
    header_lines: list[str] = []
    entries: list[BootEntry] = []
    default_label = ""
    current: BootEntry | None = None

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if current is None:
            if match := re.match(r"^LABEL\s+(\S+)", stripped, re.I):
                current = BootEntry(label=match.group(1))
                entries.append(current)
                continue
            if match := re.match(r"^DEFAULT\s+(\S+)", stripped, re.I):
                default_label = match.group(1)
            header_lines.append(raw_line)
            continue

        if match := re.match(r"^LABEL\s+(\S+)", stripped, re.I):
            current = BootEntry(label=match.group(1))
            entries.append(current)
            continue
        if not stripped or stripped.startswith("#"):
            current.extra_lines.append(raw_line)
            continue
        if match := re.match(r"^MENU\s+LABEL\s+(.+)$", stripped, re.I):
            current.menu_label = match.group(1).strip()
        elif match := re.match(r"^LINUX\s+(.+)$", stripped, re.I):
            current.linux = match.group(1).strip()
        elif match := re.match(r"^INITRD\s+(.+)$", stripped, re.I):
            current.initrd = match.group(1).strip()
        elif match := re.match(r"^FDT\s+(.+)$", stripped, re.I):
            current.fdt = match.group(1).strip()
        elif match := re.match(r"^OVERLAYS\s+(.+)$", stripped, re.I):
            items = [item.strip() for item in match.group(1).split(",") if item.strip()]
            current.overlays.extend(items)
        elif match := re.match(r"^APPEND\s+(.+)$", stripped, re.I):
            current.append = match.group(1).strip()
        else:
            current.extra_lines.append(raw_line)

    return ExtlinuxConfig(default_label=default_label, header_lines=header_lines, entries=entries)


def render_extlinux(cfg: ExtlinuxConfig) -> str:
    lines: list[str] = []
    default_written = False
    for line in cfg.header_lines:
        if re.match(r"^\s*DEFAULT\s+\S+", line, re.I):
            lines.append(f"DEFAULT {cfg.default_label}")
            default_written = True
        else:
            lines.append(line)
    if not default_written and cfg.default_label:
        lines.insert(0, f"DEFAULT {cfg.default_label}")
    if lines and lines[-1].strip():
        lines.append("")

    for idx, entry in enumerate(cfg.entries):
        if idx > 0 and lines and lines[-1].strip():
            lines.append("")
        lines.append(f"LABEL {entry.label}")
        if entry.menu_label:
            lines.append(f"      MENU LABEL {entry.menu_label}")
        if entry.linux:
            lines.append(f"      LINUX {entry.linux}")
        if entry.fdt:
            lines.append(f"      FDT {entry.fdt}")
        if entry.initrd:
            lines.append(f"      INITRD {entry.initrd}")
        if entry.append:
            lines.append(f"      APPEND {entry.append}")
        if entry.overlays:
            lines.append(f"      OVERLAYS {','.join(entry.overlays)}")
        lines.extend(entry.extra_lines)
    return "\n".join(lines).rstrip() + "\n"


def _read_fdt_compatible(dtb_path: Path) -> list[str]:
    fdtget = shutil.which("fdtget")
    if not fdtget:
        return []
    proc = subprocess.run([fdtget, str(dtb_path), "/", "compatible"], capture_output=True, text=True, check=False, timeout=10)
    if proc.returncode != 0:
        return []
    return [tok.strip() for tok in proc.stdout.split() if tok.strip()]


def _fdt_has_symbols(dtb_path: Path) -> bool:
    fdtget = shutil.which("fdtget")
    if not fdtget:
        return True
    proc = subprocess.run([fdtget, "-p", str(dtb_path), "/__symbols__"], capture_output=True, text=True, check=False, timeout=10)
    return proc.returncode == 0 and bool(proc.stdout.strip())


def check_gmsl2_kernel_modules(kernel_release: str | None = None, modules_root: Path = Path("/lib/modules")) -> dict[str, bool]:
    kver = kernel_release or os.uname().release
    base = modules_root / kver
    found: dict[str, bool] = {"z_max96724": False, "z_ar0820_5300_9295": False}
    if not base.is_dir():
        return found
    for mod in list(found):
        if any(base.rglob(f"{mod}.ko*")):
            found[mod] = True
    return found


def validate_dtb_and_overlays(
    dtb_path: Path,
    overlays: list[Path],
    identity: BoardIdentity,
    *,
    force: bool = False,
) -> ValidationReport:
    report = ValidationReport(ok=True)
    if not dtb_path.is_file():
        report.ok = False
        report.errors.append(f"DTB 文件不存在: {dtb_path}")
        return report
    try:
        magic = dtb_path.read_bytes()[:4]
    except OSError as exc:
        report.ok = False
        report.errors.append(f"无法读取 DTB: {exc}")
        return report
    if magic != FDT_MAGIC:
        report.ok = False
        report.errors.append(f"{dtb_path.name} 不是合法的二进制 FDT/DTB 文件（魔数不匹配，请勿直接传入 .dts 源码）")
        return report

    for ov in overlays:
        if not ov.is_file():
            report.ok = False
            report.errors.append(f"Overlay 文件不存在: {ov}")
            continue
        try:
            ov_magic = ov.read_bytes()[:4]
        except OSError as exc:
            report.ok = False
            report.errors.append(f"无法读取 Overlay {ov}: {exc}")
            continue
        if ov_magic != FDT_MAGIC:
            report.ok = False
            report.errors.append(f"{ov.name} 不是合法的二进制 DTBO 文件")

    if not report.ok:
        return report

    dtb_compat = _read_fdt_compatible(dtb_path)
    report.dtb_compatible = dtb_compat
    if dtb_compat and identity.compatible:
        dtb_skus = set(re.findall(r"p\d{4}-\d{4}", " ".join(dtb_compat)))
        board_skus = set(re.findall(r"p\d{4}-\d{4}", " ".join(identity.compatible)))
        # Exclude carrier board prefix p3768-0000 when comparing SOM SKUs if module SKUs exist.
        dtb_som = {s for s in dtb_skus if not s.startswith("p3768-")}
        board_som = {s for s in board_skus if not s.startswith("p3768-")}
        if dtb_som and board_som and not (dtb_som & board_som):
            msg = f"模组 SKU 不匹配：本机为 {sorted(board_som)}，目标 DTB 为 {sorted(dtb_som)}"
            if force:
                report.warnings.append(f"{msg}（已通过 --force 忽略）")
            else:
                report.ok = False
                report.errors.append(msg + "（拒绝写入以防变砖；确认无误可加 --dtb-force）")
        dtb_soc = _extract_soc(dtb_compat)
        if dtb_soc and identity.soc and dtb_soc != identity.soc:
            msg = f"SoC 平台不匹配：本机为 {identity.soc}，目标 DTB 为 {dtb_soc}"
            if force:
                report.warnings.append(f"{msg}（已通过 --force 忽略）")
            else:
                report.ok = False
                report.errors.append(msg)

    report.has_symbols = _fdt_has_symbols(dtb_path)
    if overlays:
        if not report.has_symbols:
            report.ok = False
            report.errors.append(f"{dtb_path.name} 缺少 __symbols__ 符号表，无法叠加 {len(overlays)} 个 Overlay")
        else:
            fdtoverlay = shutil.which("fdtoverlay")
            if fdtoverlay:
                with tempfile.TemporaryDirectory(prefix="jetson_dtb_verify_") as tmpdir:
                    merged = Path(tmpdir) / "merged.dtb"
                    proc = subprocess.run(
                        [fdtoverlay, "-i", str(dtb_path), "-o", str(merged), *(str(p) for p in overlays)],
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=30,
                    )
                    if proc.returncode != 0 or not merged.is_file():
                        detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
                        report.ok = False
                        report.errors.append(f"fdtoverlay 合并预演失败（存在节点或符号冲突）: {detail}")
                    else:
                        report.overlay_merged = True
            else:
                report.warnings.append("系统未安装 fdtoverlay，已跳过离线合并预演")

        # Advisory check if GMSL2 overlay is included.
        if any("zuojisi" in p.name.lower() or "gmsl" in p.name.lower() for p in overlays):
            mods = check_gmsl2_kernel_modules(identity.kernel_release)
            missing_mods = [name for name, present in mods.items() if not present]
            if missing_mods:
                report.warnings.append(
                    f"已包含 GMSL2 Overlay，但当前内核（{identity.kernel_release}）未找到驱动模块: "
                    f"{', '.join(missing_mods)}（请确认已安装对应版本的 GMSL2 .ko 驱动）"
                )

    return report


def list_boot_backups(backup_dir: Path = EXTLINUX_BACKUP_DIR) -> list[Path]:
    if not backup_dir.is_dir():
        return []
    return sorted(backup_dir.glob("extlinux.conf.*.bak"), reverse=True)


def list_installed_overlays(boot_dir: Path = Path("/boot")) -> list[Path]:
    if not boot_dir.is_dir():
        return []
    overlays = sorted(boot_dir.glob("*.dtbo"))
    custom_ov_dir = boot_dir / "dtb" / "jetson-test" / "overlays"
    if custom_ov_dir.is_dir():
        overlays.extend(sorted(custom_ov_dir.glob("*.dtbo")))
    return overlays


def current_dtb_summary(
    extlinux_path: Path = EXTLINUX_PATH,
    backup_dir: Path = EXTLINUX_BACKUP_DIR,
) -> dict[str, Any]:
    """Read-only snapshot of active extlinux DTB/Overlay status (used by CLI & Web Jtop)."""
    text = _read_text(extlinux_path)
    if not text:
        return {"available": False, "active_label": None, "fdt": None, "overlays": [], "backups": 0}
    cfg = parse_extlinux(text)
    active = cfg.active_entry()
    return {
        "available": True,
        "active_label": cfg.default_label or (active.label if active else None),
        "fdt": active.fdt if active and active.fdt else None,
        "fdt_name": Path(active.fdt).name if active and active.fdt else "默认固件 DTB",
        "overlays": list(active.overlays) if active else [],
        "overlay_names": [Path(p).name for p in (active.overlays if active else [])],
        "labels": [e.label for e in cfg.entries],
        "backups": len(list_boot_backups(backup_dir)),
    }


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)


def apply_dtb_configuration(
    *,
    source_dtb: Path | None,
    overlays: list[Path] | None,
    keep_existing_overlays: bool = True,
    menu_description: str = "",
    force: bool = False,
    dry_run: bool = False,
    extlinux_path: Path = EXTLINUX_PATH,
    backup_dir: Path = EXTLINUX_BACKUP_DIR,
    custom_dtb_dir: Path = CUSTOM_DTB_DIR,
    identity: BoardIdentity | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Safely validate, back up, copy DTB/DTBO, and write independent extlinux LABEL."""
    ident = identity or detect_board_identity()
    if not extlinux_path.is_file():
        return False, {"errors": [f"未找到启动配置文件: {extlinux_path}"]}

    original_text = extlinux_path.read_text(encoding="utf-8")
    cfg = parse_extlinux(original_text)
    active = cfg.active_entry()
    primary = cfg.get_entry("primary") or active
    if primary is None:
        return False, {"errors": ["extlinux.conf 中未找到有效启动项"]}

    # Determine target base DTB path.
    if source_dtb is not None:
        target_dtb_src = source_dtb.expanduser().resolve()
        dest_dtb = custom_dtb_dir / target_dtb_src.name
        fdt_boot_path = str(dest_dtb)
    else:
        existing_fdt = (active.fdt if active and active.fdt else "") or (primary.fdt if primary.fdt else "")
        if not existing_fdt:
            # Find default /boot/dtb/kernel_*.dtb when primary relies on firmware FDT.
            stock = sorted(Path("/boot/dtb").glob("kernel_*.dtb"))
            if not stock:
                return False, {"errors": ["当前启动项未显式配置 FDT 且 /boot/dtb 下无默认内核 DTB"]}
            existing_fdt = str(stock[0])
        target_dtb_src = Path(existing_fdt)
        dest_dtb = target_dtb_src
        fdt_boot_path = existing_fdt

    # Resolve final overlay list.
    resolved_overlays: list[Path] = []
    if keep_existing_overlays and active and active.overlays:
        for item in active.overlays:
            resolved_overlays.append(Path(item))
    if overlays:
        for ov in overlays:
            ov_path = ov.expanduser().resolve()
            if ov_path not in resolved_overlays:
                resolved_overlays.append(ov_path)

    validation = validate_dtb_and_overlays(target_dtb_src, resolved_overlays, ident, force=force)
    if not validation.ok:
        return False, {
            "errors": validation.errors,
            "warnings": validation.warnings,
            "validation": validation,
        }

    # Determine final /boot paths for overlays.
    final_overlay_paths: list[str] = []
    overlays_to_copy: list[tuple[Path, Path]] = []
    for ov in resolved_overlays:
        if str(ov).startswith("/boot/"):
            final_overlay_paths.append(str(ov))
        else:
            dest_ov = custom_dtb_dir / "overlays" / ov.name
            overlays_to_copy.append((ov, dest_ov))
            final_overlay_paths.append(str(dest_ov))

    # Build or update isolated custom LABEL, preserving primary & JetsonIO untouched!
    label_desc = menu_description or (
        f"Jetson_test Custom ({dest_dtb.name}"
        + (f" + {len(final_overlay_paths)} overlay" if final_overlay_paths else "")
        + ")"
    )
    new_entry = BootEntry(
        label=CUSTOM_LABEL,
        menu_label=label_desc,
        linux=(active.linux if active and active.linux else primary.linux) or "/boot/Image",
        initrd=(active.initrd if active and active.initrd else primary.initrd) or "/boot/initrd",
        fdt=fdt_boot_path,
        overlays=final_overlay_paths,
        append=(active.append if active and active.append else primary.append),
    )

    updated_entries = [e for e in cfg.entries if e.label != CUSTOM_LABEL]
    updated_entries.append(new_entry)
    new_cfg = ExtlinuxConfig(
        default_label=CUSTOM_LABEL,
        header_lines=list(cfg.header_lines),
        entries=updated_entries,
    )
    rendered = render_extlinux(new_cfg)

    sha256 = hashlib.sha256(target_dtb_src.read_bytes()).hexdigest()[:16]
    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "previous_default": cfg.default_label,
        "new_default": CUSTOM_LABEL,
        "fdt": fdt_boot_path,
        "fdt_sha256_short": sha256,
        "overlays": final_overlay_paths,
        "warnings": validation.warnings,
        "overlay_merged_ok": validation.overlay_merged,
        "backup_path": None,
    }
    if dry_run:
        return True, summary

    if os.geteuid() != 0 and str(extlinux_path).startswith("/boot/"):
        return False, {"errors": ["写入 /boot 与 extlinux.conf 需要 root 权限（请使用 sudo）"]}

    # Backup original extlinux.conf before any modification.
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"extlinux.conf.{stamp}.bak"
    shutil.copy2(extlinux_path, backup_path)
    summary["backup_path"] = str(backup_path)

    # Copy DTB and external overlays into isolated custom folder.
    if source_dtb is not None and target_dtb_src != dest_dtb:
        dest_dtb.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target_dtb_src, dest_dtb)
    for src_ov, dst_ov in overlays_to_copy:
        dst_ov.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_ov, dst_ov)

    _atomic_write_text(extlinux_path, rendered)
    return True, summary


def rollback_extlinux(
    *,
    to_primary: bool = False,
    backup_file: Path | None = None,
    extlinux_path: Path = EXTLINUX_PATH,
    backup_dir: Path = EXTLINUX_BACKUP_DIR,
) -> tuple[bool, str]:
    if os.geteuid() != 0 and str(extlinux_path).startswith("/boot/"):
        return False, "回滚 extlinux.conf 需要 root 权限（请使用 sudo）"
    if not extlinux_path.is_file():
        return False, f"未找到 {extlinux_path}"

    if to_primary:
        cfg = parse_extlinux(extlinux_path.read_text(encoding="utf-8"))
        if cfg.get_entry("primary") is None:
            return False, "extlinux.conf 中不存在 primary 启动项"
        cfg.default_label = "primary"
        _atomic_write_text(extlinux_path, render_extlinux(cfg))
        return True, "已将默认启动项切换回原厂 primary（重启后生效）"

    target = backup_file
    if target is None:
        backups = list_boot_backups(backup_dir)
        if not backups:
            return False, "未找到历史 extlinux.conf 备份（可选择切回原厂 primary）"
        target = backups[0]
    if not target.is_file():
        return False, f"备份文件不存在: {target}"
    _atomic_write_text(extlinux_path, target.read_text(encoding="utf-8"))
    return True, f"已从备份恢复 extlinux.conf: {target.name}（重启后生效）"
