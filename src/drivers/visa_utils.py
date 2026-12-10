# =====================================================================
# FILE: drivers/visa_utils.py
# Universal PyVISA resource helpers (USB/USBTMC, GPIB, TCPIP, ASRL)
# =====================================================================
try:
    import pyvisa
    PYVISA_AVAILABLE = True
except ImportError:
    pyvisa = None
    PYVISA_AVAILABLE = False


NO_VISA_PLACEHOLDER = "(No VISA device detected)"


def sanitize_visa_address(addr):
    """Return stripped VISA address, or empty string if it is the UI placeholder."""
    s = str(addr or "").strip()
    return "" if s == NO_VISA_PLACEHOLDER else s


def _visa_interface_tag(res_str):
    up = str(res_str or "").upper()
    if up.startswith("USB"):
        return "[USB]"
    if up.startswith("GPIB"):
        return "[GPIB]"
    if up.startswith("TCPIP"):
        return "[LAN]"
    if up.startswith("ASRL"):
        return "[COM]"
    return "[VISA]"


def _open_visa_resource(rm, addr, timeout_ms=5000, crlf_term=False):
    """Open any VISA resource (USB/USBTMC, GPIB, TCPIP, ASRL) with safe termination and timeout."""
    clean_addr = sanitize_visa_address(addr)
    if not clean_addr:
        raise ValueError("MISSING / NOT DETECTED: No VISA device connected or selected.")
    inst = rm.open_resource(clean_addr)
    inst.timeout = int(timeout_ms)
    up = clean_addr.upper()
    if crlf_term or up.startswith("ASRL"):
        inst.read_termination = "\r\n"
        inst.write_termination = "\r\n"
    elif up.startswith("USB") or (up.startswith("TCPIP") and "SOCKET" in up):
        inst.read_termination = "\n"
        inst.write_termination = "\n"
    return inst


def list_visa_resources(rm=None, patterns=("USB?*::INSTR", "GPIB?*::INSTR")):
    """
    Fast, resilient VISA resource discovery across independent patterns.
    Scanning USB and GPIB in separate try/except blocks ensures a missing GPIB
    interface never blocks USBTMC discovery.
    """
    if not PYVISA_AVAILABLE:
        return []
    own_rm = rm is None
    found = []
    seen = set()
    try:
        if own_rm:
            rm = pyvisa.ResourceManager()
        for pat in patterns:
            try:
                res_list = rm.list_resources(pat)
            except Exception:
                res_list = ()
            for r in res_list:
                s = str(r).strip()
                if s and s not in seen:
                    seen.add(s)
                    found.append(s)
    except Exception:
        pass
    finally:
        if own_rm and rm is not None:
            try:
                rm.close()
            except Exception:
                pass
    return found
