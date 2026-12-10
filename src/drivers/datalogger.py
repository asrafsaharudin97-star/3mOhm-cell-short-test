# =====================================================================
# FILE: drivers/datalogger.py
# Persistent TCP LAN Datalogger Adapters:
#   - Yokogawa GP10/GP20 (4-digit, Port 34318)
#   - Yokogawa DX/FX1000 (3-digit, Port 34318)
# =====================================================================
import re
import socket
import time
from src import config

logger = config.get_logger(__name__)


class _BaseTCPDatalogger:
    """Shared persistent TCP socket + 1x auto-reconnect helper for LAN dataloggers."""
    def __init__(self, ip, port):
        self.ip = ip
        self.port = int(port)
        self.sock = None

    def connect(self):
        return self._ensure_socket()

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception as exc:
                logger.debug("Datalogger socket close suppressed exception (%s:%s): %s", self.ip, self.port, exc)
            self.sock = None

    def _post_connect_handshake(self, s):
        # Gracefully handle Yokogawa GP10/GP20 optional initial connection banner / anonymous login
        if self.port == 34318:
            try:
                s.settimeout(0.25)
                banner = s.recv(512).decode("ascii", errors="ignore")
                if banner and any(tok in banner.upper() for tok in ("LOGIN", "USER", "OPEN")):
                    s.sendall(b"open anonymous\r\n")
                    try:
                        s.recv(512)
                    except socket.timeout:
                        pass
            except socket.timeout:
                pass
            except Exception as exc:
                logger.debug("Yokogawa banner drain suppressed exception (%s:%s): %s", self.ip, self.port, exc)

    def _ensure_socket(self):
        if self.sock is None:
            s = socket.create_connection((self.ip, self.port), timeout=3.0)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                self._post_connect_handshake(s)
            except Exception:
                try:
                    s.close()
                except Exception:
                    pass
                raise
            s.settimeout(2.5)
            self.sock = s
        return self.sock

    def _send_query(self, cmd_bytes, end_marker=b"\r\n"):
        last_err = None
        for attempt in range(2):
            raw = b""
            try:
                s = self._ensure_socket()
                s.sendall(cmd_bytes)
                while True:
                    chunk = s.recv(1024)
                    if not chunk:
                        raise ConnectionResetError(f"Datalogger {self.ip}:{self.port} closed TCP connection")
                    raw += chunk
                    if end_marker in raw:
                        break
                    if (
                        end_marker == b"EN\r\n"
                        and raw.endswith(b"\r\n")
                        and raw.lstrip().startswith((b"E1", b"E2", b"E3", b"E4"))
                    ):
                        break
                return raw.decode("ascii", errors="ignore")
            except socket.timeout:
                msg = (
                    f"Datalogger {self.ip}:{self.port} timed out on {cmd_bytes!r} "
                    f"(end_marker={end_marker!r}, raw={raw!r})"
                )
                logger.warning(msg)
                last_err = socket.timeout(msg)
                self.close()
                if attempt == 0:
                    continue
                raise last_err
            except (BrokenPipeError, ConnectionResetError, OSError) as e:
                last_err = e
                self.close()
                if attempt == 0:
                    continue
                raise last_err


class _BaseYokogawaDriver(_BaseTCPDatalogger):
    """Shared Yokogawa ASCII SR/SRange & FD0/FData driver differing by CH_DIGITS, READ_CMD, CONFIG_CMD, and MODEL_TAG."""
    PROFILE_NAME = "Yokogawa"
    MODEL_TAG = "Yokogawa"
    CH_DIGITS = 4
    READ_CMD = "FD0"
    CONFIG_CMD = "SR"

    @classmethod
    def normalize_ch(cls, ch):
        s = str(ch).strip().upper().replace("CH", "")
        if s.isdigit():
            return s[-cls.CH_DIGITS:].zfill(cls.CH_DIGITS)
        return s

    def configure_channels(self, core_channels, extra_channels):
        en_extras = [c for c in extra_channels if c.get("enabled", True)]
        all_channels = list(core_channels) + en_extras
        if self.CONFIG_CMD == "SR":
            try:
                self._send_query(b"OS,0\r\n", end_marker=b"\r\n")
            except Exception as exc:
                logger.debug("%s OS,0 suppressed exception: %s", self.MODEL_TAG, exc)
        for ch_cfg in all_channels:
            ch = self.normalize_ch(ch_cfg["ch"])
            mode = str(ch_cfg["mode"]).strip().upper()
            rng = str(ch_cfg["range"]).strip()
            span = ch_cfg.get("span") or config.get_default_gp10_span(mode, rng)
            cmd = f"{self.CONFIG_CMD},{ch},{mode},{rng},{float(span[0]):.1f},{float(span[1]):.1f}"
            ack = self._send_query((cmd + "\r\n").encode("ascii"), end_marker=b"\r\n").strip()
            if "E0" not in ack:
                raise RuntimeError(f"{self.MODEL_TAG} rejected '{cmd}' -> Response: '{ack}'")
        return f"{self.MODEL_TAG} CONFIGURED ({self.ip}:{self.port}) -> 4 Primary + {len(en_extras)} Extra (E0 OK)."

    def read_channels(self, core_channels, extra_channels):
        en_extras = [c for c in extra_channels if c.get("enabled", True)]
        all_cfgs = list(core_channels) + en_extras
        norm_map = {str(c["ch"]).strip(): self.normalize_ch(c["ch"]) for c in all_cfgs}
        unique_norm = list(dict.fromkeys(norm_map.values()))

        def _query_read_cmd(cmd_str):
            resp = self._send_query((cmd_str + "\r\n").encode("ascii"), end_marker=b"EN\r\n")
            stripped = resp.lstrip()
            if stripped.startswith(("E1", "E2", "E3", "E4")):
                err_line = stripped.splitlines()[0].strip()
                raise RuntimeError(f"{self.MODEL_TAG} error on '{cmd_str}' -> Response: '{err_line}'")
            return resp.splitlines()

        lines = []
        use_single = False
        if all(ch.isdigit() for ch in unique_norm):
            nums = [int(ch) for ch in unique_norm]
            if (max(nums) - min(nums)) <= 20:
                min_ch = min(unique_norm, key=int)
                max_ch = max(unique_norm, key=int)
                lines = _query_read_cmd(f"{self.READ_CMD},{min_ch},{max_ch}")
                use_single = True
        if not use_single:
            for ch in unique_norm:
                lines.extend(_query_read_cmd(f"{self.READ_CMD},{ch},{ch}"))

        values_norm = {}
        units_norm = {}
        for line in lines:
            for ch in unique_norm:
                m_ch = re.search(rf"(?:^|\s){re.escape(ch)}(?:\s|$)", line)
                if m_ch:
                    tail = line[m_ch.end():]
                    m_num = re.search(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?", tail)
                    if m_num:
                        values_norm[ch] = float(m_num.group(0))
                        units_norm[ch] = tail[:m_num.start()].strip()

        if len(values_norm) < len(unique_norm):
            raise ValueError(
                f"Incomplete {self.MODEL_TAG} reading ({len(values_norm)}/{len(unique_norm)} channels): {lines}"
            )

        self.last_units = {raw_ch: units_norm.get(n_ch, "") for raw_ch, n_ch in norm_map.items()}
        return {raw_ch: values_norm[n_ch] for raw_ch, n_ch in norm_map.items()}


class YokogawaGPDriver(_BaseYokogawaDriver):
    """Primary adapter: Yokogawa GP10 / GP20 (SMARTDAC+, TCP 34318, 4-digit channels)."""
    PROFILE_NAME = "Yokogawa GP10 / GP20 (SMARTDAC+)"
    MODEL_TAG = "GP10/GP20"
    CH_DIGITS = 4
    READ_CMD = "FData,0"
    CONFIG_CMD = "SRangeAI"

    @staticmethod
    def _format_span_val(mode, rng, val):
        if mode == "TC":
            return f"{float(val):.1f}"
        if rng == "1V":
            return f"{float(val):.4f}"
        if rng in ("20mV", "2V", "6V"):
            return f"{float(val):.3f}"
        if rng in ("60mV", "200mV", "20V", "50V", "100V"):
            return f"{float(val):.2f}"
        return f"{float(val):.1f}"

    @classmethod
    def format_range_cmd(cls, ch_cfg):
        ch = cls.normalize_ch(ch_cfg["ch"])
        mode = str(ch_cfg["mode"]).strip().upper()
        if mode in ("DCV", "V", "VOLT"):
            mode = "VOLT"
        rng = str(ch_cfg.get("range") or (config.DEFAULT_TC_TYPE if mode == "TC" else "6V")).strip()
        span = ch_cfg.get("span") or config.get_default_gp10_span(mode, rng)
        lo_str = cls._format_span_val(mode, rng, span[0])
        hi_str = cls._format_span_val(mode, rng, span[1])
        return f"{cls.CONFIG_CMD},{ch},{mode},{rng},OFF,{lo_str},{hi_str}"

    def configure_channels(self, core_channels, extra_channels):
        en_extras = [c for c in extra_channels if c.get("enabled", True)]
        all_channels = list(core_channels) + en_extras
        for ch_cfg in all_channels:
            cmd = self.format_range_cmd(ch_cfg)
            ack = self._send_query((cmd + "\r\n").encode("ascii"), end_marker=b"\r\n").strip()
            if "E0" not in ack:
                ch = self.normalize_ch(ch_cfg["ch"])
                try:
                    cur_fmt = self._send_query(
                        f"FRangeAI,{ch},{ch}\r\n".encode("ascii"), end_marker=b"EN\r\n"
                    ).strip()
                    logger.debug("%s FRangeAI,%s,%s readback:\n%s", self.MODEL_TAG, ch, ch, cur_fmt)
                except Exception as diag_exc:
                    logger.debug("%s FRangeAI diagnostic failed: %s", self.MODEL_TAG, diag_exc)
                raise RuntimeError(f"{self.MODEL_TAG} rejected '{cmd}' -> Response: '{ack}'")
        time.sleep(0.8)
        return f"{self.MODEL_TAG} CONFIGURED ({self.ip}:{self.port}) -> 4 Primary + {len(en_extras)} Extra (E0 OK)."


class YokogawaDXFXDriver(_BaseYokogawaDriver):
    """Adapter: Yokogawa DX1000/DX2000 & FX1000 Series (TCP 34260, 3-digit channels)."""
    PROFILE_NAME = "Yokogawa DX / FX1000 Series"
    MODEL_TAG = "DX/FX1000"
    CH_DIGITS = 3

    @staticmethod
    def _recv_handshake_reply(s):
        raw = b""
        while True:
            chunk = s.recv(512)
            if not chunk:
                break
            raw += chunk
            if b"\r\n" in raw or b"\n" in raw:
                break
        return raw.decode("ascii", errors="ignore")

    def _post_connect_handshake(self, s):
        """Perform Yokogawa DX/FX1000 plain-text ASCII login handshake (admin/0, fallback user/empty)."""
        # 1. Drain initial login prompt banner (e.g. E1 402 "Select username from 'admin' or 'user'.")
        try:
            s.settimeout(0.5)
            self._recv_handshake_reply(s)
        except socket.timeout:
            pass
        except Exception as exc:
            logger.debug("DX/FX1000 banner drain suppressed exception (%s:%s): %s", self.ip, self.port, exc)

        last_resp = ""
        for username, password in (("admin", "0"), ("user", "")):
            s.settimeout(2.0)
            s.sendall(f"{username}\r\n".encode("ascii"))
            resp = self._recv_handshake_reply(s)
            resp_up = resp.strip().upper()
            last_resp = resp.strip()

            if resp_up.startswith(("E0", "EA")):
                # Direct login success (no password line required)
                return

            if resp_up.startswith(("E1 403", "E1 404")):
                # Username rejected or session limit reached -> try fallback user
                continue

            # Password prompt (not E0/EA and not E1 403/404) -> send password line
            s.sendall(f"{password}\r\n".encode("ascii"))
            pw_resp = self._recv_handshake_reply(s)
            pw_up = pw_resp.strip().upper()
            last_resp = pw_resp.strip()
            if pw_up.startswith(("E0", "EA")):
                return
        raise RuntimeError(
            f"{self.MODEL_TAG} ASCII login failed ({self.ip}:{self.port}) -> Response: '{last_resp}'"
        )

    _VOLT_SPAN_SCALE = {
        "20mV": 100.0,
        "60mV": 100.0,
        "200mV": 100.0,
        "2V": 1000.0,
        "6V": 1000.0,
        "20V": 100.0,
        "50V": 100.0,
        "100V": 100.0,
    }

    @classmethod
    def format_range_cmd(cls, ch_cfg):
        raw_ch = str(ch_cfg["ch"]).strip().upper().replace("CH", "")
        ch_num = str(int(raw_ch)) if raw_ch.isdigit() else raw_ch
        mode_raw = str(ch_cfg["mode"]).strip().upper()
        if "TC" in mode_raw:
            mode = "TC"
        elif any(tok in mode_raw for tok in ("DCV", "VOLT", "V")):
            mode = "VOLT"
        else:
            mode = mode_raw

        rng = str(ch_cfg.get("range") or (config.DEFAULT_TC_TYPE if mode == "TC" else "6V")).strip()
        if mode == "VOLT" and rng == "1V":
            rng = "2V"
        span = ch_cfg.get("span") or config.get_default_gp10_span(mode, rng)
        scale = 10.0 if mode == "TC" else cls._VOLT_SPAN_SCALE.get(rng, 1000.0)
        lo_int = int(round(float(span[0]) * scale))
        hi_int = int(round(float(span[1]) * scale))
        return f"SR{ch_num},{mode},{rng},{lo_int},{hi_int}"

    def configure_channels(self, core_channels, extra_channels):
        en_extras = [c for c in extra_channels if c.get("enabled", True)]
        all_channels = list(core_channels) + en_extras
        for ch_cfg in all_channels:
            cmd = self.format_range_cmd(ch_cfg)
            ack = self._send_query((cmd + "\r\n").encode("ascii"), end_marker=b"\r\n").strip()
            if "E0" not in ack:
                raise RuntimeError(f"{self.MODEL_TAG} rejected '{cmd}' -> Response: '{ack}'")
        return f"{self.MODEL_TAG} CONFIGURED ({self.ip}:{self.port}) -> 4 Primary + {len(en_extras)} Extra (E0 OK)."

    def close(self):
        if self.sock is not None:
            try:
                self.sock.settimeout(0.5)
                self.sock.sendall(b"quit\r\n")
            except Exception as exc:
                logger.debug("DX/FX1000 quit command suppressed exception (%s:%s): %s", self.ip, self.port, exc)
        super().close()


def _create_datalogger_driver(profile_name, ip, port):
    prof = config.DATALOGGER_PROFILES.get(
        profile_name, config.DATALOGGER_PROFILES[config.DEFAULT_DATALOGGER_PROFILE]
    )
    drv_key = prof["driver"]
    if drv_key == "yokogawa_dxfx":
        return YokogawaDXFXDriver(ip, port)
    return YokogawaGPDriver(ip, port)
