# =====================================================================
# FILE: drivers/psu.py
# Programmable DC Power Supply Adapters (SCPI Single/Dual & HP Legacy)
# =====================================================================
import time
from src import config


class _BasePSUAdapter:
    DRIVER_ID = "base"

    def __init__(self, inst=None, channel=1):
        self.inst = inst
        self.channel = max(1, int(channel))

    def bind(self, inst):
        self.inst = inst

    def set_mosfet(self, state: bool, volt: float = config.MOSFET_DEFAULT_VOLT, curr: float = 1.0):
        raise NotImplementedError

    def safe_off(self):
        self.set_mosfet(False)

    def verify_off(self) -> bool:
        self.safe_off()
        return True


class SCPISinglePSU(_BasePSUAdapter):
    """Keysight / Agilent Single-Output SCPI PSU (E3633A, E3632A, 6652A, N5770A, N8759A)."""
    DRIVER_ID = "scpi_single"

    def set_mosfet(self, state: bool, volt: float = config.MOSFET_DEFAULT_VOLT, curr: float = 1.0):
        if self.inst is None:
            raise RuntimeError("PSU VISA session is not connected.")
        if state:
            self.inst.write(f"VOLT {float(volt):.2f}")
            self.inst.write(f"CURR {float(curr):.3f}")
            self.inst.write("OUTP ON")
        else:
            self.inst.write("OUTP OFF")

    def verify_off(self) -> bool:
        if self.inst is None:
            return False
        self.inst.write("OUTP OFF")
        time.sleep(0.1)
        resp = self.inst.query("OUTP?").strip().upper()
        return resp in ("0", "OFF") or resp.startswith("0") or resp.startswith("OFF")


class SCPIDualPSU(_BasePSUAdapter):
    """Keysight / Agilent Dual-Output SCPI PSU (E3647A, E3648A)."""
    DRIVER_ID = "scpi_dual"

    def set_mosfet(self, state: bool, volt: float = config.MOSFET_DEFAULT_VOLT, curr: float = 1.0):
        if self.inst is None:
            raise RuntimeError("PSU VISA session is not connected.")
        ch = min(max(1, int(self.channel)), 2)
        self.inst.write(f"INST:SEL OUT{ch}")
        if state:
            self.inst.write(f"VOLT {float(volt):.2f}")
            self.inst.write(f"CURR {float(curr):.3f}")
            self.inst.write("OUTP ON")
        else:
            self.inst.write("OUTP OFF")

    def verify_off(self) -> bool:
        if self.inst is None:
            return False
        ch = min(max(1, int(self.channel)), 2)
        self.inst.write(f"INST:SEL OUT{ch}")
        self.inst.write("OUTP OFF")
        time.sleep(0.1)
        resp = self.inst.query("OUTP?").strip().upper()
        return resp in ("0", "OFF") or resp.startswith("0") or resp.startswith("OFF")


class HPLegacySinglePSU(_BasePSUAdapter):
    """HP Legacy Single-Output HP-IB PSU (6032A, 6033A)."""
    DRIVER_ID = "hp_legacy_single"

    def set_mosfet(self, state: bool, volt: float = config.MOSFET_DEFAULT_VOLT, curr: float = 1.0):
        if self.inst is None:
            raise RuntimeError("PSU VISA session is not connected.")
        if state:
            self.inst.write(f"VSET {float(volt):.2f}")
            self.inst.write(f"ISET {float(curr):.3f}")
            self.inst.write("OUT 1")
        else:
            self.inst.write("OUT 0")

    def verify_off(self) -> bool:
        if self.inst is None:
            return False
        self.inst.write("OUT 0")
        time.sleep(0.1)
        resp = self.inst.query("OUT?").strip().upper()
        return resp in ("0", "OFF") or resp.startswith("0") or resp.startswith("OFF")


class HPLegacyMultiPSU(_BasePSUAdapter):
    """HP Legacy Multi-Channel HP-IB PSU (6621A, 6624A)."""
    DRIVER_ID = "hp_legacy_multi"

    def set_mosfet(self, state: bool, volt: float = config.MOSFET_DEFAULT_VOLT, curr: float = 1.0):
        if self.inst is None:
            raise RuntimeError("PSU VISA session is not connected.")
        ch = min(max(1, int(self.channel)), 4)
        if state:
            self.inst.write(f"VSET {ch},{float(volt):.2f}")
            self.inst.write(f"ISET {ch},{float(curr):.3f}")
            self.inst.write(f"OUT {ch},1")
        else:
            self.inst.write(f"OUT {ch},0")

    def verify_off(self) -> bool:
        if self.inst is None:
            return False
        ch = min(max(1, int(self.channel)), 4)
        self.inst.write(f"OUT {ch},0")
        time.sleep(0.1)
        resp = self.inst.query(f"OUT? {ch}").strip().upper()
        return resp in ("0", "OFF") or resp.startswith("0") or resp.startswith("OFF")


def _create_psu_driver(profile_name, inst=None, channel=1):
    prof = config.PSU_PROFILES.get(
        profile_name, config.PSU_PROFILES[config.DEFAULT_PSU_PROFILE]
    )
    drv = prof["driver"]
    ch = min(max(1, int(channel)), int(prof.get("max_ch", 1)))
    if drv == "scpi_dual":
        return SCPIDualPSU(inst=inst, channel=ch)
    if drv == "hp_legacy_single":
        return HPLegacySinglePSU(inst=inst, channel=1)
    if drv == "hp_legacy_multi":
        return HPLegacyMultiPSU(inst=inst, channel=ch)
    return SCPISinglePSU(inst=inst, channel=1)


def _match_psu_profile(idn_text):
    """Match *IDN? or legacy ID? response tokens to a supported PSU profile."""
    up = str(idn_text or "").upper()
    if any(tok in up for tok in ("E3647", "E3648")):
        return "Keysight / Agilent Dual SCPI (E3647A / E3648A)"
    if any(tok in up for tok in ("6032", "6033")):
        return "HP Legacy Single (6032A / 6033A)"
    if any(tok in up for tok in ("6621", "6624")):
        return "HP Legacy Multi-Ch (6621A / 6624A)"
    if any(tok in up for tok in ("E3633", "E3632", "6652", "N5770", "N8759", "E36", "POWER", "PSU")):
        return "Keysight / Agilent SCPI (E3633A / E3632A / 6652A / N5770A / N8759A)"
    return None
