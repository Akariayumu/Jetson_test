from __future__ import annotations

from pathlib import Path

from factory_test.dtb_manager import (
    BoardIdentity,
    CUSTOM_LABEL,
    FDT_MAGIC,
    apply_dtb_configuration,
    detect_board_identity,
    jetpack_dir_from_l4t,
    parse_extlinux,
    render_extlinux,
    resolve_catalog_dtb,
    rollback_extlinux,
    validate_dtb_and_overlays,
)


SAMPLE_EXTLINUX = """TIMEOUT 30
DEFAULT JetsonIO

MENU TITLE L4T boot options

LABEL primary
      MENU LABEL primary kernel
      LINUX /boot/Image
      INITRD /boot/initrd
      APPEND ${cbootargs} root=PARTUUID=1111 rw rootwait

LABEL JetsonIO
      MENU LABEL Custom Header Config: <CSI Jetson Camera zuojisi>
      LINUX /boot/Image
      FDT /boot/dtb/kernel_tegra234-p3768-0000+p3767-0000-nv-super.dtb
      INITRD /boot/initrd
      APPEND ${cbootargs} root=PARTUUID=1111 rw rootwait
      OVERLAYS /boot/tegra234-p3737-camera-zuojisi-overlay.dtbo
"""


def _nx_identity() -> BoardIdentity:
    return BoardIdentity(
        model="NVIDIA Jetson Orin NX Engineering Reference Developer Kit Super",
        compatible=["nvidia,p3768-0000+p3767-0000-super", "nvidia,p3767-0000", "nvidia,tegra234"],
        sku="p3767-0000",
        sku_label="Jetson Orin NX 16GB",
        soc="tegra234",
        l4t_release="R39.2.1",
        jetpack_dir="jetpack-7.2",
        kernel_release="6.8.12-1021-tegra",
    )


def test_l4t_and_sku_catalog_matching(tmp_path):
    assert jetpack_dir_from_l4t("# R39 (release), REVISION: 2.1") == ("R39.2.1", "jetpack-7.2")
    assert jetpack_dir_from_l4t("# R36 (release), REVISION: 4.3") == ("R36.4.3", "jetpack-6.2")
    assert jetpack_dir_from_l4t("# R36 (release), REVISION: 5.2") == ("R36.5.2", "jetpack-6.2.2")
    assert jetpack_dir_from_l4t("# R35 (release), REVISION: 6.1") == ("R35.6.1", "jetpack-5.1.5-super")
    assert jetpack_dir_from_l4t("# R35 (release), REVISION: 6.0") == ("R35.6.0", "jetpack-5.1.4")

    # Verify Orin NX 16G (p3767-0000) resolves both usb and usb-uartb.
    nx = _nx_identity()
    rel_usb, err = resolve_catalog_dtb("usb", nx)
    assert err == "" and rel_usb == "orin-nano-nx-usb-config/jetpack-7.2/orin_nx_16g_jp7.dtb"
    rel_uart, err = resolve_catalog_dtb("usb-uartb", nx)
    assert err == "" and rel_uart == "orin-nano-nx-usb-uartb-config/jetpack-7.2/orin_nx_16g_jp7_usb_uartb.dtb"

    # Verify Orin Nano Production (p3767-0003) vs DevKit (p3767-0005) distinction on JP7.2.
    compat = tmp_path / "compatible"
    model = tmp_path / "model"
    rel = tmp_path / "nv_tegra_release"
    model.write_text("NVIDIA Jetson Orin Nano DevKit\x00", encoding="utf-8")
    rel.write_text("# R39 (release), REVISION: 2.1\n", encoding="utf-8")

    compat.write_bytes(b"nvidia,p3768-0000+p3767-0003-super\x00nvidia,p3767-0003\x00nvidia,tegra234\x00")
    nano_prod = detect_board_identity(model_path=model, compat_path=compat, release_path=rel)
    assert resolve_catalog_dtb("usb", nano_prod)[0] == "orin-nano-nx-usb-config/jetpack-7.2/orin_nano_8g_jp7.dtb"

    compat.write_bytes(b"nvidia,p3768-0000+p3767-0005-super\x00nvidia,p3767-0005\x00nvidia,tegra234\x00")
    nano_dk = detect_board_identity(model_path=model, compat_path=compat, release_path=rel)
    assert resolve_catalog_dtb("usb", nano_dk)[0] == "orin-nano-nx-usb-config/jetpack-7.2/orin_nano_8gb.dtb"


def test_validation_rejects_bad_magic_and_cross_sku(tmp_path, monkeypatch):
    nx = _nx_identity()
    bad_dts = tmp_path / "plain.dts"
    bad_dts.write_text("/dts-v1/; / {};\n", encoding="utf-8")
    res_bad = validate_dtb_and_overlays(bad_dts, [], nx)
    assert res_bad.ok is False
    assert "魔数不匹配" in res_bad.errors[0]

    nano_dtb = tmp_path / "orin_nano_8g_jp7.dtb"
    nano_dtb.write_bytes(FDT_MAGIC + b"\x00" * 64)
    monkeypatch.setattr(
        "factory_test.dtb_manager._read_fdt_compatible",
        lambda path: ["nvidia,p3768-0000+p3767-0003-super", "nvidia,p3767-0003", "nvidia,tegra234"],
    )
    monkeypatch.setattr("factory_test.dtb_manager._fdt_has_symbols", lambda path: True)

    res_mismatch = validate_dtb_and_overlays(nano_dtb, [], nx, force=False)
    assert res_mismatch.ok is False
    assert "模组 SKU 不匹配" in res_mismatch.errors[0]

    res_forced = validate_dtb_and_overlays(nano_dtb, [], nx, force=True)
    assert res_forced.ok is True
    assert any("忽略" in w for w in res_forced.warnings)


def test_apply_preserves_primary_and_gmsl2_overlay_and_supports_rollback(tmp_path, monkeypatch):
    extlinux = tmp_path / "extlinux" / "extlinux.conf"
    backups = tmp_path / "extlinux" / "backups"
    custom_dir = tmp_path / "dtb" / "jetson-test"
    extlinux.parent.mkdir(parents=True)
    extlinux.write_text(SAMPLE_EXTLINUX, encoding="utf-8")

    # Create fake valid FDT DTB and overlay
    new_dtb = tmp_path / "orin_nx_16g_jp7_usb_uartb.dtb"
    new_dtb.write_bytes(FDT_MAGIC + b"\x00" * 64)
    ov_file = tmp_path / "tegra234-p3737-camera-zuojisi-overlay.dtbo"
    ov_file.write_bytes(FDT_MAGIC + b"\x00" * 32)
    extlinux.write_text(
        SAMPLE_EXTLINUX.replace("/boot/tegra234-p3737-camera-zuojisi-overlay.dtbo", str(ov_file)),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "factory_test.dtb_manager._read_fdt_compatible",
        lambda path: ["nvidia,p3768-0000+p3767-0000-super", "nvidia,p3767-0000", "nvidia,tegra234"],
    )
    monkeypatch.setattr("factory_test.dtb_manager._fdt_has_symbols", lambda path: True)
    monkeypatch.setattr("factory_test.dtb_manager.shutil.which", lambda name: None if name == "fdtoverlay" else f"/usr/bin/{name}")

    ok, info = apply_dtb_configuration(
        source_dtb=new_dtb,
        overlays=None,
        keep_existing_overlays=True,
        menu_description="Jetson_test USB-UARTB",
        extlinux_path=extlinux,
        backup_dir=backups,
        custom_dtb_dir=custom_dir,
        identity=_nx_identity(),
    )
    assert ok is True
    assert info["new_default"] == CUSTOM_LABEL
    assert Path(info["backup_path"]).is_file()
    assert (custom_dir / "orin_nx_16g_jp7_usb_uartb.dtb").is_file()

    parsed = parse_extlinux(extlinux.read_text(encoding="utf-8"))
    assert parsed.default_label == CUSTOM_LABEL
    assert parsed.get_entry("primary") is not None
    assert parsed.get_entry("JetsonIO") is not None
    custom = parsed.get_entry(CUSTOM_LABEL)
    assert custom is not None
    assert custom.fdt.endswith("orin_nx_16g_jp7_usb_uartb.dtb")
    assert any("zuojisi-overlay.dtbo" in ov for ov in custom.overlays)

    # Rollback to primary keeps backups intact and switches DEFAULT.
    ok_p, _ = rollback_extlinux(to_primary=True, extlinux_path=extlinux, backup_dir=backups)
    assert ok_p is True
    assert parse_extlinux(extlinux.read_text(encoding="utf-8")).default_label == "primary"

    # Rollback to latest backup restores exact pre-change content (JetsonIO).
    ok_b, _ = rollback_extlinux(to_primary=False, extlinux_path=extlinux, backup_dir=backups)
    assert ok_b is True
    restored = parse_extlinux(extlinux.read_text(encoding="utf-8"))
    assert restored.default_label == "JetsonIO"
    assert restored.get_entry(CUSTOM_LABEL) is None
    assert "LABEL primary" in render_extlinux(restored)
