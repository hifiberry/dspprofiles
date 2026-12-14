Profiles for the DSP add-on

| profile | program | core rate | checksum |
|---|---|---|---|
| `dsp-addon-96-14.xml` | v14 | 96 kHz | |
| `dsp-addon-96-15.xml` | v15 | 96 kHz | F195C42FB8BFD877F7342E79CEF77753 |
| `dsp-addon-192-15dp.xml` | v15, double-precision filters ("DP192") | 192 kHz | 0FD794A304179760F9A1DBE8AC23AC95 |
| `dsp-addon-192-15dp-spdifcapture.xml` | DP192 + S/PDIF input sent to the Pi | 192 kHz | 0FD794A304179760F9A1DBE8AC23AC95 |

## DP192: v15 with double-precision filters at 192 kHz

`dsp-addon-v15-dp192.dspproj` is `dsp-addon-v15.dspproj` with two changes, made by script:

1. All 8 filter banks (IIR_A–D, IIR_L/R, ToneControl_L/R) switched from *Second Order › Single Precision ›
   Multichannel* to *Double Precision* (`EQGenFilterDPS300Alg`), same layout, stages and wiring.
2. Core rate 192 kHz (`START_PULSE` 4, `ASRC_OUT_RATE0/1/7` = 5).

At a 192 kHz core, single-precision biquads cannot realize low-frequency filters: a 140 Hz LR4 crossover or a 68 Hz
room-correction PEQ came out level-dependent or flat. Double precision fixes that.

- Load: 781 cycles = 51 % at 192 kHz (v15 single precision at 192 kHz: 777).
- Every DM0 parameter address is **+4** compared with v15 (enableSPDIF 4750 → 4754, volumeLimitPi 37 → 41,
  volumeControl 57 → 61, IIR_A 375 → 379, …). The profile metadata lists the new addresses.
  Stored settings are keyed by the program checksum, so settings saved for v15 are not applied to DP192.
- Profile name "DSP add-on DP192 (192 kHz)"; the capture variant adds " + S/PDIF capture". Both are community
  profiles (`author` / `authorURL` metadata), not made by HiFiBerry.
- Coefficients keep the 5-word 8.24 format.
- No `checksum_sha1` yet: `tools/enrich-checksums.py` needs a live DSP.
- Running on a DSP add-on (Raspberry Pi 4, Amp100) since 2026-11-12.

Reproduce the project byte for byte (sha256 `932aa37a1d4f2945…`):
```
python3 tools/dspaddon/to_double_precision.py dspaddon/dsp-addon-v15.dspproj a.dspproj
python3 tools/dspaddon/set_core_rate.py a.dspproj dsp-addon-v15-dp192.dspproj 192
```
The tools edit the .NET BinaryFormatter file through a lossless reader/writer (`tools/dspaddon/nrbf.py`) and refuse
to run if a round trip is not byte-identical.

## S/PDIF capture: the optical input on the Pi

The DSP add-on's SDATA_OUT3 is wired to the Pi's I2S data-in (GPIO20). Five register writes send the S/PDIF
receiver there through ASRC2, which the program does not use. ASRC7 keeps feeding the core, so playback is
unchanged. Like `spdif2pi` on the DAC+ DSP, but that script's ASRC6 drives the amp outputs on the DSP add-on.

| register | name | v15 / DP192 | capture |
|---|---|---|---|
| 0xF102 | ASRC_INPUT2 | 0x0000 | 0x0003 (S/PDIF receiver) |
| 0xF142 | ASRC_OUT_RATE2 | 0x0000 | 0x0004 (SDATA_OUT3 rate) |
| 0xF194 | SOUT_SOURCE20 | 0x003B (ASRC7) | 0x0013 (ASRC2) |
| 0xF195 | SOUT_SOURCE21 | 0x003B (ASRC7) | 0x0000 |
| 0xF21C | SERIAL_BYTE_7_0 | 0x0040 | 0x6C40 (SDATA_OUT3 clock slave on the Pi's I2S clocks) |

- Register-only: program, checksum and parameter addresses are unchanged, which is why both DP192 profiles have the
  same checksum.
- The tap carries the raw input (after the ASRC, before volume/EQ/crossover) at the Pi's I2S rate.
- Measured after applying it on a DSP add-on: ASRC_LOCK 0xF580 0xC3 → 0xC7 (ASRC2 locked), ASRC2 ratio 0xF584 = 0x1000
  (48 kHz in / 48 kHz out); ASRC7 ratio, S/PDIF lock, audio and checksum unchanged.
- The Pi needs a capture device on the I2S link: the `dsp_capture` parameter of the `hifiberry-amp100` overlay
  (raspberrypi/linux#7814). The I2S clocks come from the card, so they run only while playback is open.

`dsp-addon-192-15dp-spdifcapture.xml` is not installed by the package; use it only together with the capture driver.

Tools in `tools/dspaddon/`:
- `tap_trial.sh show|apply|revert`: RAM-only trial through sigmatcpserver's REST API (port 13141), with readback.
  A power cycle also reverts it.
- `make_tap_profile.py <profile.xml> <eeprom.bin> <out.xml> <out.bin> [--revert]`: adds (or removes) the five
  registers in a v15-layout profile and its self-boot image, checks the image against the XML pages and that the
  program is unchanged. Given `dsp-addon-192-15dp.xml` and its self-boot image it regenerates
  `dsp-addon-192-15dp-spdifcapture.xml` byte for byte. The EEPROM images of both DP192 profiles, the
  out-of-tree capture driver kit and the full write-up are in
  https://github.com/xc0f0c0bx/hifiberry-dsp-spdif-capture.
