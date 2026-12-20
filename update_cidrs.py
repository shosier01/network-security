import ipaddress
import json
import time
import urllib.request

# Primary T-Mobile USA ASN (AS21928); add legacy/regional ASNs here if needed
ASNS = ["AS21928"]

OUTPUT_IPV4 = "tmobile_ipv4.txt"
OUTPUT_IPV6 = "tmobile_ipv6.txt"

def get_prefixes(asn: str) -> list[str]:
    url = f"https://ripe.net{asn}"
    req = urllib.request.Request(url, headers={"User-Agent": "UniFi-EDL-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return [p["prefix"] for p in data.get("data", {}).get("prefixes", [])]

def main():
    v4_nets, v6_nets = [], []

    for asn in ASNS:
        for prefix in get_prefixes(asn):
            try:
                net = ipaddress.ip_network(prefix, strict=False)
                if net.version == 4:
                    v4_nets.append(net)
                else:
                    v6_nets.append(net)
            except ValueError:
                continue
        time.sleep(0.2)

    collapsed_v4 = list(ipaddress.collapse_addresses(v4_nets))
    collapsed_v6 = list(ipaddress.collapse_addresses(v6_nets))

    with open(OUTPUT_IPV4, "w") as f:
        f.write("\n".join(str(n) for n in collapsed_v4) + "\n")

    with open(OUTPUT_IPV6, "w") as f:
        f.write("\n".join(str(n) for n in collapsed_v6) + "\n")

    print(f"Wrote {len(collapsed_v4)} IPv4 and {len(collapsed_v6)} IPv6 CIDRs.")

if __name__ == "__main__":
    main()
