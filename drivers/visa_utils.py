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
    inst = rm.open_resource(addr)
    inst.timeout = int(timeout_ms)
    up = str(addr or "").upper()
    if crlf_term or up.startswith("ASRL"):
        inst.read_termination = "\r\n"
        inst.write_termination = "\r\n"
    elif up.startswith("TCPIP") and "SOCKET" in up:
        inst.read_termination = "\n"
        inst.write_termination = "\n"
    return inst
