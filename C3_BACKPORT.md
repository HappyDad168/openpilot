# openpilot `v1.0.1` Backport for comma 3 (`tici`)

> **Disclaimer:** This is an **unofficial community backport** of openpilot `v1.0.1` (targeting AGNOS 20.8) to the original **comma 3 (`tici`)**. It is **not affiliated with, endorsed by, or supported by comma.ai**. Provided under the [MIT License](LICENSE), **AS IS, WITH NO WARRANTY OF ANY KIND** — use at your own risk.

Companion repositories (branch `c3-backport`):
- **AGNOS 20.8 OS & Kernel:** [`nyaasen/agnos-builder`](https://github.com/nyaasen/agnos-builder/tree/c3-backport) (uses [`nyaasen/agnos-kernel-sdm845`](https://github.com/nyaasen/agnos-kernel-sdm845/tree/c3-backport))
- **opendbc:** [`nyaasen/opendbc`](https://github.com/nyaasen/opendbc/tree/c3-backport) (submodule `opendbc_repo`)

---

## Safety & Fork Compliance

This backport is **strictly hardware-enablement only**:

- **Zero modifications** to:
  - `panda/` submodule (kept at upstream `2ac5253ddb`)
  - `opendbc/safety/`
  - `panda_safety.cc`
  - `controls/`
  - `modeld/`
  - Driver monitoring (`monitoring/`)
  - Excessive actuation / safety checks (`selfdrived/`)
  - `cereal/`
- **Unmodified signed panda firmware preserved:** Keeps comma.ai's stock signed `v0.10.0` STM32F413 (`dos`) panda firmware intact on the comma 3. `pandad.py` explicitly refuses to flash H7 panda firmware onto `dos`.

---

## Hardware-Only Changes Summary

- **`tici` HAL & Device Support:**
  - Restored `DeviceType::TICI` (`openpilot/common/hardware/comma/hardware.h`), USB IRQ affinity (`hardware.py`), MAX98089 `tici` audio EQ (`amplifier.py`), NVMe wipe on factory reset (`tici_reset.py`), and `set_ir_power()` early return on `tici` (C3 drives IR via panda rather than PMIC LED sysfs).
- **AR0231 Cameras (`camerad`):**
  - Restored the `AR0231` sensor driver and register tables (`ar0231.cc`, `ar0231_registers.h`, `sensor.h`).
  - Populated `ImageSensor::AR0231` (index 1) in `bps_blobs.h` from `OX03C10` (matching 1928×1208 RAW12 `out_scale=1` geometry) so ISP BPS processing has valid blobs.
  - Disabled `staggered_sof` at runtime for AR0231/`tici` (`hw.h`, `spectra.cc`) because stock `v0.10.0` `dos` firmware pulses all three FSIN lines simultaneously.
  - Restored the `6.0` AR0231 light-sensor exposure scale factor in `ui_state.py`.
- **USB `dos` Panda Transport (`pandad`):**
  - Restored `libusb` `PandaUsbHandle` (`panda_comms.cc`, `panda_comms.h`) alongside the untouched SPI transport, skipping SPI probing on `tici` and accepting the legacy `0xbbaa` USB VID.
  - Added a `health_v16_t` telemetry translator in `panda.cc` for unmodified stock `v0.10.0` `dos` firmware, switched `Panda::serial_read()` to control read `0xe0` for `dos`, and tuned `wait_for_panda` USB re-enumeration timing (`pandad.py`).
- **Automatic openpilot & `tici`-Safe AGNOS OTA Updates (with Bootloader Brick-Prevention Guard):**
  - Both openpilot git updates and comma 3 (`tici`) AGNOS OTA updates work automatically via the built-in UI updater (`openpilot/system/updated/updated.py`, `openpilot/common/hardware/comma/agnos.py`, and `launch_chffrplus.sh`).
  - Added `openpilot/system/hardware/comma/agnos_tici.json`, containing **strictly only `boot` and `system`** A/B partitions (zero bootloader partitions: no `xbl`, `xbl_config`, `abl`, `aop`, or `devcfg`).
  - On `tici`, `updated.py` and `launch_chffrplus.sh` select `agnos_tici.json` exclusively (skipping AGNOS OTA if `agnos_tici.json` is missing rather than touching stock `agnos.json`), and `agnos.py` enforces a strict partition allowlist (`boot` and `system` with `has_ab: true` only) that rejects any bootloader partition with `RuntimeError` unless explicitly overridden with `ALLOW_TICI_AGNOS_OTA=1`.
- **UI, Audio, Logging & AGNOS 20.8 `runit`:**
  - Set `tici` default UI refresh rate to **20 Hz** (`openpilot/system/ui/lib/application.py`), restored MAX98089 `soundd` ambient/base volume calibration (`openpilot/selfdrive/ui/soundd.py`), and added `TICI` livestream encoder dimensions (`1152×720` in `openpilot/system/loggerd/loggerd.h`).
  - Guarded the legacy `systemd-cat` `networkd` loop in `launch_chffrplus.sh` on AGNOS 20.8 `runit` where `/etc/service/networkd` manages `networkd`.
- **Toyota Compatibility (`nyaasen/opendbc`):**
  - Aligned `MAX_STEER_RATE_FRAMES = 18` in `opendbc/car/toyota/carcontroller.py` to match the stock `v0.10.0` `dos` panda firmware rule (`min_valid_request_frames = 18`) without touching any safety code.

---

## Live Verified comma 3 (`tici`) Hardware Results

Verified on real comma 3 (`tici`) hardware running AGNOS 20.8 (`nyaasen/agnos-builder` `c3-backport`) + this branch:

| Subsystem | Verification Result |
| --- | --- |
| **OS Boot** | Clean AGNOS 20.8 (`runit`, Linux `4.9.103`) cold boot on preserved AGNOS 12.8 `tici` bootloaders |
| **Cameras (`camerad`)** | 3× AR0231 (road, wide, driver) streaming cleanly at 20 FPS with simultaneous FSIN |
| **Driving Model (`modeld`)** | Adreno 630 GPU inference ~32 ms with 0% frame drops |
| **Driver Monitoring (`dmonitoringmodeld`)** | ~13.5 ms inference |
| **UI** | raylib UI rendering cleanly via hardware `sde_rotator` at 20 Hz |
| **Panda (`pandad`)** | USB `dos` (STM32F413, stock `v0.10.0`) detected, healthy telemetry, no firmware overwrite |
| **Sensors & GNSS** | LSM6DS3 IMU (`sensord`) and u-blox GNSS (`pigeond`) operational |
| **Storage** | Internal NVMe SSD mounted at `/data/media` |
| **Connectivity** | Wi-Fi and LTE modem operational |

---

## Requirements & Setup

### Option A — Hands-Free Install from Stock AGNOS 12.8 (no SSH / laptop needed)
1. On a stock **comma 3 (`tici`)** running AGNOS 12.8, open **Custom Software** in setup and enter:
   ```text
   https://installer.comma.ai/nyaasen/c3-backport
   ```
   *(or just `nyaasen/c3-backport` on the setup screen).*
2. The stock AGNOS 12.8 installer clones this branch and launches `launch_chffrplus.sh`. `agnos_init` detects that the bundled `glibc 2.38` raylib `updater` binary cannot run on AGNOS 12.8 and automatically falls back to `agnos.py --swap agnos_tici.json`, streaming **only `boot` and `system`** of AGNOS 20.8 (`v20.8-c3`) to the **inactive A/B slot** (leaving stock AGNOS 12.8 bootloaders and the existing slot untouched for rollback), verifying SHA-256 hashes, swapping slots, and rebooting into AGNOS 20.8.
3. On first boot in AGNOS 20.8, `launch_chffrplus.sh` automatically materializes Git LFS models via `tools/lfs.sh pull`, builds openpilot `v1.0.1`, and starts openpilot.

### Option B — Fresh Install on a Comma 3 Already Running AGNOS 20.8 (`v20.8-c3`)
1. If flashing AGNOS 20.8 first (over SSH via `agnos.py --swap agnos_tici.json` or USB-C `fastboot` from [`nyaasen/agnos-builder` release `v20.8-c3`](https://github.com/nyaasen/agnos-builder/releases/tag/v20.8-c3)), follow the bootloader warning strictly: **NEVER flash 3X/four bootloaders (`xbl`, `xbl_config`, `abl`, `aop`, `devcfg`) onto a comma 3** — flash only `boot` and `system` to the inactive A/B slot.
2. In AGNOS 20.8 setup, choose **Custom Software** and enter:
   ```text
   https://github.com/nyaasen/openpilot/releases/latest/download/installer
   ```
   *(Note: do **not** use `installer.comma.ai/nyaasen/c3-backport` once already on AGNOS 20.8 — comma's AGNOS 20.8 installer generator serves an upstream binary whose `HardwareComma::get_device_type()` only includes `tizi`/`mici` and aborts on `tici`. The `installer` asset on this repo's GitHub Release is built from this branch with `tici` support and `nolfs` clone flags enabled.)*

### Manual Clone & Automatic Updates
- **Manual clone:**
  ```sh
  git clone -b c3-backport --recurse-submodules https://github.com/nyaasen/openpilot.git
  ```
  Submodules `panda`, `msgq_repo`, `rednose_repo`, `teleoprtc_repo`, and `tinygrad_repo` remain pointed at upstream; only `opendbc_repo` points to `../opendbc.git`.
- **Automatic Updates:** Once installed on `c3-backport`, both openpilot git updates and `tici`-safe `boot`+`system`-only AGNOS OTAs (`openpilot/system/hardware/comma/agnos_tici.json`) are downloaded and applied automatically through the built-in UI updater, while bootloader partitions remain strictly blocked on `tici`.
