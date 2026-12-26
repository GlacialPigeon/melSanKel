"""Synthetic offline config: no personal host values."""
def sample_config(username="operator", domain="test-lab.duckdns.org", ip="192.0.2.20", uid=1101, gid=1102):
    from setup_config import FORMAT_VERSION
    return {
        "meta": {"format_version": FORMAT_VERSION},
        "system": {
            "username": username, "uid": uid, "gid": gid,
            "hostname": "test-host", "timezone": "Etc/UTC",
            "architecture": "aarch64", "os_id": "debian", "os_version": "13",
            "os_family": "debian", "os_codename": "trixie", "os_support": "supported",
        },
        "network": {"interface": "eth0", "host_ip": ip, "gateway": "192.0.2.1", "stable_ip": "router"},
        "domain": {"name": domain, "provider": "duckdns"},
        "access": {"outside": "tailscale"},
        "paths": {"stacks_dir": "/opt/stacks"},
        "images": {"mode": "verified"},
    }
