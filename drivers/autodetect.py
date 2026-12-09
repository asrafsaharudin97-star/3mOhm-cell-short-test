# =====================================================================
# FILE: drivers/autodetect.py
# Universal VISA (USB/GPIB/TCPIP/ASRL) & Concurrent LAN Datalogger Scanner
# =====================================================================
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
import config
from drivers.visa_utils import PYVISA_AVAILABLE, pyvisa, _visa_interface_tag, _open_visa_resource
from drivers.psu import _match_psu_profile

logger = config.get_logger(__name__)


def _get_local_subnets():
    """Return unique local IPv4 /24 subnet prefixes (e.g. '192.168.1')."""
    ips = set()
    try:
        hostname = socket.gethostname()
        _, _, addr_list = socket.gethostbyname_ex(hostname)
        for ip in addr_list:
            if ip and not ip.startswith("127."):
                ips.add(ip)
    except Exception as exc:
        logger.debug("Hostname subnet lookup suppressed exception: %s", exc)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.add(ip)
    except Exception as exc:
        logger.debug("UDP route subnet lookup suppressed exception: %s", exc)

    subnets = []
    for ip in sorted(ips):
        parts = ip.split(".")
        if len(parts) == 4:
            prefix = ".".join(parts[:3])
            if prefix not in subnets:
                subnets.append(prefix)
    return subnets


def _probe_tcp_port(ip, port, timeout=0.3):
    try:
        with socket.create_connection((ip, int(port)), timeout=timeout):
            return (ip, int(port))
    except Exception:
        return None


def _drain_yokogawa_banner(sock):
    try:
        sock.settimeout(0.25)
        banner = sock.recv(512).decode("ascii", errors="ignore")
        if banner and any(tok in banner.upper() for tok in ("LOGIN", "USER", "OPEN")):
            sock.sendall(b"open anonymous\r\n")
            try:
                sock.recv(512)
            except socket.timeout:
                pass
    except Exception as exc:
        logger.debug("Yokogawa banner drain suppressed exception: %s", exc)
    sock.settimeout(1.5)


def _identify_lan_datalogger(ip, port):
    """Distinguish Yokogawa GP10/GP20 vs DX/FX1000 on port 34318, or Graphtec GL820/840 on port 8023."""
    if int(port) == 8023:
        try:
            with socket.create_connection((ip, 8023), timeout=1.5) as s:
                s.settimeout(1.5)
                s.sendall(b"*IDN?\r\n")
                resp = s.recv(512).decode("ascii", errors="ignore").strip()
                info = resp if resp else f"Graphtec GL ({ip}:8023)"
                return "Graphtec GL820 / GL840", info
        except Exception:
            return "Graphtec GL820 / GL840", f"Graphtec GL ({ip}:8023)"

    # Port 34318: probe 4-digit GP10/GP20 first, then 3-digit DX/FX1000
    try:
        with socket.create_connection((ip, 34318), timeout=1.5) as s:
            _drain_yokogawa_banner(s)
            s.sendall(b"FData,0,0001,0001\r\n")
            resp = s.recv(1024).decode("ascii", errors="ignore")
            if "0001" in resp and "E1" not in resp:
                return "Yokogawa GP10 / GP20 (SMARTDAC+)", f"Yokogawa GP10/GP20 ({ip}:34318)"
    except Exception as exc:
        logger.debug("GP10/GP20 probe suppressed exception (%s:34318): %s", ip, exc)
    try:
        with socket.create_connection((ip, 34318), timeout=1.5) as s:
            _drain_yokogawa_banner(s)
            s.sendall(b"FD0,001,001\r\n")
            resp = s.recv(1024).decode("ascii", errors="ignore")
            if "001" in resp and "E1" not in resp:
                return "Yokogawa DX / FX1000 Series", f"Yokogawa DX/FX1000 ({ip}:34318)"
    except Exception as exc:
        logger.debug("DX/FX1000 probe suppressed exception (%s:34318): %s", ip, exc)
    return "Yokogawa GP10 / GP20 (SMARTDAC+)", f"Yokogawa Datalogger ({ip}:{port})"


def auto_detect_real_equipment(gp10_port=config.DEFAULT_GP10_PORT):
    """
    Scan ALL PyVISA resources (USB/USBTMC, GPIB, TCPIP/LAN, ASRL/Serial) for PSU,
    Oscilloscope, and Chamber, and scan local /24 LAN subnet(s) on TCP ports
    34318 (Yokogawa) and 8023 (Graphtec).
    """
    result = {
        "chamber": {"found": False, "address": "", "info": "Not Found"},
        "psu": {"found": False, "address": "", "info": "Not Found"},
        "inj_psu": {"found": False, "address": "", "info": "Not Found"},
        "gp10": {"found": False, "address": "", "info": "Not Found"},
        "scope": {"found": False, "address": "", "info": "Not Found"},
        "all_visa_resources": [],
        "logs": [],
    }
    logs = result["logs"]
    logs.append("AUTO-DETECT (REAL): Starting universal VISA (USB/GPIB/LAN/COM) & LAN datalogger scan...")

    # --- 1. UNIVERSAL VISA SCAN VIA PYVISA ---
    if not PYVISA_AVAILABLE:
        logs.append("  [VISA] Skipped: 'pyvisa' is not installed (pip install pyvisa).")
    else:
        rm = None
        try:
            rm = pyvisa.ResourceManager()
            try:
                visa_resources = list(rm.list_resources("?*::INSTR"))
            except Exception:
                visa_resources = list(rm.list_resources())
            logs.append(f"  [VISA] Discovered {len(visa_resources)} resource(s): {visa_resources}")

            for res in visa_resources:
                inst = None
                identified = False
                tag = _visa_interface_tag(res)
                is_asrl = res.upper().startswith("ASRL")
                is_gpib = res.upper().startswith("GPIB")
                idn = ""
                try:
                    inst = _open_visa_resource(rm, res, timeout_ms=800 if is_asrl else 1500)
                    try:
                        idn = inst.query("*IDN?").strip()
                    except Exception:
                        idn = ""

                    # Fallback to legacy HP-IB ID? query on GPIB if *IDN? fails or returns empty
                    if not idn and is_gpib:
                        try:
                            inst.timeout = 1000
                            idn = inst.query("ID?").strip()
                            if idn:
                                logs.append(f"  {tag} {res} -> Legacy ID?: {idn}")
                        except Exception:
                            idn = ""
                    elif idn:
                        logs.append(f"  {tag} {res} -> *IDN?: {idn}")

                    if idn:
                        idn_up = idn.upper()
                        matched_psu = _match_psu_profile(idn)

                        if "MSO9104" in idn_up:
                            prof = "Keysight Infiniium (MSO9104A)"
                            result["scope"] = {"found": True, "address": res, "profile": prof, "tag": tag, "info": idn}
                            logs.append(f"  Scope detected {tag}: {idn} @ {res}")
                            identified = True
                        elif ("MSO6104" in idn_up) or ("DSOX2024" in idn_up) or (
                            ("MSO" in idn_up or "DSO" in idn_up) and ("KEYSIGHT" in idn_up or "AGILENT" in idn_up)
                        ):
                            prof = "Keysight InfiniiVision (MSO6104A / DSOX2024A)"
                            result["scope"] = {"found": True, "address": res, "profile": prof, "tag": tag, "info": idn}
                            logs.append(f"  Scope detected {tag}: {idn} @ {res}")
                            identified = True
                        elif ("RTO1024" in idn_up) or ("ROHDE" in idn_up and "RTO" in idn_up):
                            prof = "Rohde & Schwarz (RTO1024)"
                            result["scope"] = {"found": True, "address": res, "profile": prof, "tag": tag, "info": idn}
                            logs.append(f"  Scope detected {tag}: {idn} @ {res}")
                            identified = True
                        elif ("WP950" in idn_up) or ("LECROY" in idn_up):
                            prof = "Teledyne LeCroy (WP950)"
                            result["scope"] = {"found": True, "address": res, "profile": prof, "tag": tag, "info": idn}
                            logs.append(f"  Scope detected {tag}: {idn} @ {res}")
                            identified = True
                        elif ("PDL" in idn_up) or ("ESPEC" in idn_up):
                            result["chamber"] = {"found": True, "address": res, "tag": tag, "info": idn}
                            logs.append(f"  Chamber detected {tag}: {idn} @ {res}")
                            identified = True
                        elif matched_psu:
                            psu_entry = {
                                "found": True,
                                "address": res,
                                "addr": res,
                                "psu_profile": matched_psu,
                                "profile": matched_psu,
                                "tag": tag,
                                "idn": idn,
                                "info": idn,
                            }
                            if not result["psu"]["found"]:
                                result["psu"] = psu_entry
                                logs.append(f"  PSU (MOSFET) detected {tag}: {idn} @ {res}")
                            elif not result["inj_psu"]["found"]:
                                result["inj_psu"] = psu_entry
                                logs.append(f"  PSU (Injection) detected {tag}: {idn} @ {res}")
                            else:
                                logs.append(f"  Additional PSU detected {tag}: {idn} @ {res}")
                            identified = True
                except Exception as exc:
                    logger.debug("VISA probe suppressed exception (%s): %s", res, exc)

                # Fallback to Espec PDL-3J legacy commands (ROM? / MON?) on GPIB/ASRL
                if not identified and inst is not None and not result["chamber"]["found"] and (is_gpib or is_asrl):
                    try:
                        inst.read_termination = "\r\n"
                        inst.write_termination = "\r\n"
                        inst.timeout = 800 if is_asrl else 1500
                        for cmd in ("ROM?", "MON?"):
                            try:
                                resp = inst.query(cmd).strip()
                                if resp:
                                    idn = f"Espec PDL-3J ({cmd}: {resp})"
                                    result["chamber"] = {"found": True, "address": res, "tag": tag, "info": idn}
                                    logs.append(f"  Chamber detected {tag}: {idn} @ {res}")
                                    identified = True
                                    break
                            except Exception:
                                continue
                    except Exception as exc:
                        logger.debug("Espec legacy probe suppressed exception (%s): %s", res, exc)

                # Record responsive VISA resources (or non-ASRL resources) for GUI dropdowns
                if idn or not is_asrl:
                    result["all_visa_resources"].append({"address": res, "tag": tag, "idn": idn})

                if inst is not None:
                    try:
                        inst.close()
                    except Exception as exc:
                        logger.debug("VISA close suppressed exception (%s): %s", res, exc)
        except Exception as e:
            logs.append(f"  [VISA] Scan error: {e}")
        finally:
            if rm is not None:
                try:
                    rm.close()
                except Exception as exc:
                    logger.debug("VISA ResourceManager close suppressed exception: %s", exc)

    # --- 2. LAN SCAN FOR YOKOGAWA (34318) & GRAPHTEC (8023) DATALOGGERS ---
    subnets = _get_local_subnets()
    if not subnets:
        logs.append("  [LAN ] No local IPv4 /24 subnet detected for datalogger scan.")
    else:
        scan_ports = [34318, 8023]
        logs.append(
            f"  [LAN ] Scanning subnet(s) {', '.join(s + '.0/24' for s in subnets)} "
            f"on TCP ports 34318 (Yokogawa) & 8023 (Graphtec)..."
        )
        candidates = [
            (f"{prefix}.{host}", port)
            for prefix in subnets
            for host in range(1, 255)
            for port in scan_ports
        ]
        found_hit = None
        with ThreadPoolExecutor(max_workers=48) as executor:
            futures = [executor.submit(_probe_tcp_port, ip, port, 0.3) for ip, port in candidates]
            for fut in as_completed(futures):
                hit = fut.result()
                if hit and not found_hit:
                    found_hit = hit

        if found_hit:
            f_ip, f_port = found_hit
            profile, info = _identify_lan_datalogger(f_ip, f_port)
            result["gp10"] = {
                "found": True,
                "address": f_ip,
                "port": f_port,
                "profile": profile,
                "info": info,
            }
            logs.append(f"  [LAN ] Found {profile} -> {f_ip}:{f_port} ({info})")
        else:
            logs.append("  [LAN ] No supported datalogger found on ports 34318 or 8023.")

    logs.append("AUTO-DETECT (REAL): Scan completed.")
    return result
