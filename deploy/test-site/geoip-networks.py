"""Write the Taiwan networks of a GeoLite2 Country database as nginx `geo` lines (`<cidr> 1;`).

    uv run --no-project --with maxminddb==2.8.2 python -I geoip-networks.py DB OUT

Fails (exit 1, nothing written) unless the database answers 168.95.1.1 = TW and 8.8.8.8 = US and lists a
plausible number of Taiwan networks: a broken or empty file never replaces a working list.
"""
import ipaddress
import os
import sys

import maxminddb


def country(reader, ip):
    record = reader.get(ip) or {}
    return (record.get("country") or {}).get("iso_code")


def main(db: str, out: str) -> int:
    try:
        reader = maxminddb.open_database(db)
    except (OSError, ValueError, maxminddb.InvalidDatabaseError) as error:
        print(f"FAILED: not a usable database ({type(error).__name__})", file=sys.stderr)
        return 1
    with reader:
        if country(reader, "168.95.1.1") != "TW" or country(reader, "8.8.8.8") != "US":
            print("FAILED: database lookups are wrong", file=sys.stderr)
            return 1
        networks = set()
        for network, record in reader:
            if (record or {}).get("country", {}).get("iso_code") == "TW":
                if isinstance(network, ipaddress.IPv6Network) and network.subnet_of(ipaddress.ip_network("::ffff:0:0/96")):
                    continue  # IPv4-mapped aliases; the IPv4 networks are listed themselves
                networks.add(network)
    if len(networks) < 500:
        print(f"FAILED: only {len(networks)} Taiwan networks", file=sys.stderr)
        return 1
    ordered = sorted(networks, key=lambda n: (n.version, n))
    tmp = out + ".tmp"
    with open(tmp, "w") as file:
        file.write("# Taiwan networks (GeoLite2 Country); written by geoip-update.sh, do not edit.\n")
        file.writelines(f"{network} 1;\n" for network in ordered)
    os.chmod(tmp, 0o644)
    os.replace(tmp, out)
    print(f"{len(ordered)} Taiwan networks")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
