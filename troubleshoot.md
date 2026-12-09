# Equipment Connection Troubleshooting

Quick reference for diagnosing communication and connection faults across test instruments before or during a run.

## 1. Quick Triage (Before Deep Debugging)
- Confirm instrument power is **ON** and cables (GPIB, LAN/Ethernet, USB) are firmly seated.
- Verify target IP address / GPIB address / serial port matches your configuration.
- Clear instrument error queues (`*CLS` on SCPI scopes/PSUs) and re-test communication in a dry/idle state.

## 2. Oscilloscope (Keysight MSO6104A / DSOX2024A — GPIB / LAN / VISA)
- **Device not found / VISA timeout:** Check VISA resource string/address, confirm no other software holds an exclusive lock, and verify cable/interface status.
- **Settings not applying or `Read Scope` fails:** Confirm instrument is not locked in local/error state; run `*CLS` and retry reading/applying settings.
- **Noisy or clipped waveform:** Check probe ratio (`1X` vs `10X`), vertical scale, `20 MHz` BW limit, and single-point ground/shunt connections.

## 3. Datalogger (Yokogawa GP10 / GP20 — Ethernet / TCP)
- **Connection refused / timeout:** Verify network reachability (`ping`), IP/subnet, and port settings; ensure logger is powered and not in an unrecoverable fault state.
- **Missing or stale channel readings:** Check active channel configuration, thermocouple/input wiring, and scan interval settings on the unit.

## 4. Temperature Chamber (Espec PDL-3J) & Injection PSU (Keysight E3633A / E3632A)
- **Chamber unreachable / no response:** Check interface cable/address, controller alarm status, and chamber door/water/safety interlocks.
- **PSU not responding / output stuck:** Verify address/connection, check output state/protection trips, and ensure safe idle state before re-testing.

## 5. Escalation & Logs
- Note the exact error message, timestamp, and active step from the System Event Log and test logs before escalating hardware faults.