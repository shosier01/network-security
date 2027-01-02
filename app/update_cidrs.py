import ipaddress
import json
import os
import time
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import urlencode

# Primary T-Mobile USA ASN (AS21928); add legacy/regional ASNs here if needed
ASNS = [
    "AS21928", # T-Mobile IP Network Including 4G/5G devices
    "AS4511",  # University of Miami and UHealth Miami
    "AS30600", # Metronet IP Network (now T-Mobile)
    "AS17133", # T-Mobile Fiber and fixed-line residential internet
    "AS6614",  # Former UScellular consumer wireless infrastructure
    "AS18933", # Enterprise and MPLS transit (acquired from UScellular)
    "AS22140", # Secondary/auxiliary T-Mobile USA network block
    "AS1239",  # Legacy SprintLink backbone (often still seen in historical or enterprise transit records)
    "AS32997", # Metro by T-Mobile (inactive in BGP; traffic routes via AS21928)
    "AS16586", # Legacy Clearwire / Sprint wireless block (inactive)
    "AS10728", # Reserved/unannounced T-Mobile USA ASN
    "AS13644", # Reserved/unannounced T-Mobile USA ASN
]

# Private and internal ranges, always written first in the IPv4 list, in this order
PRIVATE_IPV4 = [
    "192.168.0.0/16",  # Private networks
    "10.0.0.0/8",      # Private networks
    "172.16.0.0/12",   # Private networks
    "127.0.0.0/8",     # Loopback (the device itself)
]

# The lists are saved in the main folder, one level above this script
MAIN_FOLDER = Path(__file__).resolve().parent.parent
OUTPUT_IPV4 = "allowed_ipv4.txt"
OUTPUT_IPV6 = "allowed_ipv6.txt"

# RIPEstat can be slow to respond, so wait longer and back off between attempts
REQUEST_TIMEOUT = 60  # seconds
RETRY_DELAYS = [10, 20, 30]  # seconds to wait after each failed attempt

def get_prefixes(asn: str) -> list[str]:
    url = f"https://stat.ripe.net/data/announced-prefixes/data.json?{urlencode({'resource': asn})}"
    req = urllib.request.Request(url, headers={"User-Agent": "UniFi-EDL-Updater/1.0"})
    last_error = None
    attempts = len(RETRY_DELAYS) + 1

    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            prefixes = data.get("data", {}).get("prefixes")
            if not isinstance(prefixes, list):
                raise ValueError(f"Unexpected RIPEstat response for {asn}")
            return [p["prefix"] for p in prefixes if isinstance(p, dict) and p.get("prefix")]
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            print(f"{asn}: attempt {attempt + 1} of {attempts} failed: {exc}", flush=True)
            if attempt < len(RETRY_DELAYS):
                time.sleep(RETRY_DELAYS[attempt])

    raise RuntimeError(f"Failed to fetch prefixes for {asn} after {attempts} attempts") from last_error

def main():
    os.chdir(MAIN_FOLDER)
    v4_nets, v6_nets = [], []

    for asn in ASNS:
        prefixes = get_prefixes(asn)
        # write_job_status.py looks for "0 ranges announced" to send an alert
        print(f"{asn}: {len(prefixes)} ranges announced", flush=True)
        for prefix in prefixes:
            try:
                net = ipaddress.ip_network(prefix, strict=False)
                if net.version == 4:
                    v4_nets.append(net)
                else:
                    v6_nets.append(net)
            except ValueError:
                continue
        time.sleep(0.2)

    # Private ranges go first; skip any announced range they already cover
    private_v4 = [ipaddress.ip_network(r) for r in PRIVATE_IPV4]
    public_v4 = [n for n in v4_nets if not any(n.subnet_of(p) for p in private_v4)]
    collapsed_v4 = private_v4 + list(ipaddress.collapse_addresses(public_v4))
    collapsed_v6 = list(ipaddress.collapse_addresses(v6_nets))

    with open(OUTPUT_IPV4, "w") as f:
        f.write("\n".join(str(n) for n in collapsed_v4) + "\n")

    with open(OUTPUT_IPV6, "w") as f:
        f.write("\n".join(str(n) for n in collapsed_v6) + "\n")

    print(f"Wrote {len(collapsed_v4)} IPv4 ({len(private_v4)} private) and {len(collapsed_v6)} IPv6 CIDRs.")

if __name__ == "__main__":
    main()
