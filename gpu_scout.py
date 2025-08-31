#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
GPU Scout - Multi-host nvidia-smi aggregator.

Usage:
  python gpu_scout.py                # scan hosts listed below or from --hosts
  python gpu_scout.py --hosts g14 g15 g16
  python gpu_scout.py --pattern 'g1* g2*'   # shell-like patterns from ~/.ssh/config
  python gpu_scout.py --csv out.csv
  python gpu_scout.py --timeout 6 --workers 8

It reads ~/.ssh/config to pick up settings like:
  Host g14
      User yuabe
      HostName g14
      Port 22
      ProxyCommand ssh pcl -W %h:%p -p 55821

Author: ChatGPT
"""
import argparse
import concurrent.futures as cf
import csv
import fnmatch
import io
import os
from pathlib import Path
import socket
import sys
from typing import Any, Dict, List, Optional, Tuple

# Third-party
try:
    import paramiko
    from paramiko.proxy import ProxyCommand
except Exception as e:
    print("This script requires 'paramiko'. Install it via: pip install paramiko", file=sys.stderr)
    raise

NVIDIA_QUERY = [
    "index",
    "name",
    "memory.total",
    "memory.used",
    "memory.free",
    "utilization.gpu",
    "temperature.gpu",
]

NVIDIA_CMD = f"nvidia-smi --query-gpu={','.join(NVIDIA_QUERY)} --format=csv,noheader,nounits"

def load_ssh_config() -> 'paramiko.SSHConfig':
    cfg = paramiko.SSHConfig()
    cfg_path = os.path.expanduser("~/.ssh/config")
    if os.path.exists(cfg_path):
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg.parse(f)
    return cfg

def expand_hosts_from_config(patterns: List[str], sshcfg: 'paramiko.SSHConfig') -> List[str]:
    """Return host alias list from ~/.ssh/config matching any of the glob patterns.
    If patterns is empty, return an empty list (caller can fallback)."""
    if not patterns:
        return []
    seen = set()
    matches: List[str] = []
    cfg_path = os.path.expanduser("~/.ssh/config")
    if not os.path.exists(cfg_path):
        return []
    with open(cfg_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.lower().startswith("#"):
                continue
            if line.lower().startswith("host "):
                parts = line.split(None, 1)
                if len(parts) == 2:
                    globs = parts[1].split()
                    for g in globs:
                        for pat in patterns:
                            if fnmatch.fnmatch(g, pat):
                                if g not in seen and g != "*":
                                    seen.add(g)
                                    matches.append(g)
    return matches

def get_ssh_params(alias: str, sshcfg: 'paramiko.SSHConfig') -> Dict[str, Any]:
    d = sshcfg.lookup(alias) if sshcfg else {}
    hostname = d.get("hostname", alias)
    user = d.get("user")
    port = int(d.get("port", 22))
    identityfile = d.get("identityfile", [])
    key_filename = identityfile if isinstance(identityfile, list) else [identityfile] if identityfile else None
    proxy_cmd = d.get("proxycommand")
    sock = ProxyCommand(proxy_cmd) if proxy_cmd else None
    return {"hostname": hostname, "username": user, "port": port, "key_filename": key_filename, "sock": sock}

def ssh_run(host_alias: str, cmd: str, timeout: float, sshcfg: 'paramiko.SSHConfig') -> Tuple[str, Optional[str], Optional[str], int]:
    """Returns (host_alias, stdout, stderr, exit_status)."""
    params = get_ssh_params(host_alias, sshcfg)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            timeout=timeout,
            banner_timeout=timeout,
            auth_timeout=timeout,
            **params,
        )
        stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        exit_status = stdout.channel.recv_exit_status()
        return (host_alias, out, err, exit_status)
    except (socket.timeout, paramiko.SSHException, OSError) as e:
        return (host_alias, None, str(e), 255)
    finally:
        try:
            client.close()
        except Exception:
            pass

def parse_nvidia_csv(text: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    reader = csv.reader(io.StringIO(text))
    for r in reader:
        if not r:
            continue
        if len(r) < len(NVIDIA_QUERY):
            r = (r + [""] * len(NVIDIA_QUERY))[: len(NVIDIA_QUERY)]
        rec = {k: v.strip() for k, v in zip(NVIDIA_QUERY, r)}
        for k in ("index", "memory.total", "memory.used", "memory.free", "utilization.gpu", "temperature.gpu"):
            try:
                rec[k] = int(rec[k])
            except Exception:
                pass
        rows.append(rec)
    return rows

def format_table(rows: List[Dict[str, Any]]) -> str:
    headers = ["host", "gpu", "name", "mem.total(MiB)", "used", "free", "util(%)", "temp(°C)"]
    body = []
    for r in rows:
        body.append([
            r.get("host", ""),
            r.get("index", ""),
            r.get("name", ""),
            r.get("memory.total", ""),
            r.get("memory.used", ""),
            r.get("memory.free", ""),
            r.get("utilization.gpu", ""),
            r.get("temperature.gpu", ""),
        ])
    body.sort(key=lambda x: (-int(x[5]) if (isinstance(x[5], int) or str(x[5]).isdigit()) else 0,
                             int(x[6]) if (isinstance(x[6], int) or str(x[6]).isdigit()) else 0,
                             str(x[0])))
    if not body:
        return "(no data)"
    cols = list(zip(*([headers] + body)))
    widths = [max(len(str(c)) for c in col) for col in cols]
    def fmt_row(row):
        return "  ".join(str(cell).ljust(w) for cell, w in zip(row, widths))
    lines = [fmt_row(headers)]
    lines.append("-" * (sum(widths) + 2 * (len(widths) - 1)))
    lines.extend(fmt_row(r) for r in body)
    return "\n".join(lines)

def main():
    parser = argparse.ArgumentParser(description="Aggregate nvidia-smi from multiple SSH hosts.")
    parser.add_argument("--hosts", nargs="*", help="Explicit host aliases (must be in ~/.ssh/config or resolvable)")
    parser.add_argument("--pattern", nargs="*", help="Glob patterns of Host entries to include (e.g., g1* g2*)")
    parser.add_argument("--timeout", type=float, default=6.0, help="SSH and command timeout (seconds)")
    parser.add_argument("--workers", type=int, default=8, help="Max concurrent SSH sessions")
    parser.add_argument("--csv", type=str, default=None, help="Write results to CSV file as well")
    args = parser.parse_args()

    sshcfg = load_ssh_config()

    default_hosts = ["g14", "g15", "g16", "g23", "g24", "g25", "g27"]
    hosts: List[str] = []
    if args.pattern:
        hosts = expand_hosts_from_config(args.pattern, sshcfg)
    if not hosts:
        hosts = args.hosts if args.hosts else default_hosts

    if not hosts:
        print("No hosts specified. Use --hosts or --pattern, or add defaults in the script.", file=sys.stderr)
        sys.exit(2)

    results: List[Tuple[str, Optional[str], Optional[str], int]] = []
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = [ex.submit(ssh_run, h, NVIDIA_CMD, args.timeout, sshcfg) for h in hosts]
        for fut in cf.as_completed(futures):
            results.append(fut.result())

    all_rows: List[Dict[str, Any]] = []
    for host, out, err, rc in results:
        if rc == 0 and out:
            rows = parse_nvidia_csv(out)
            for r in rows:
                r["host"] = host
                all_rows.append(r)
        else:
            sys.stderr.write(f"[{host}] error rc={rc}: {err or 'unknown error'}\n")

    if not all_rows:
        print("No data collected. Check connectivity, ProxyCommand, and that nvidia-smi exists on hosts.", file=sys.stderr)
        sys.exit(1)

    print(format_table(all_rows))

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["host"] + NVIDIA_QUERY)
            for r in all_rows:
                w.writerow([r.get("host", "")] + [r.get(k, "") for k in NVIDIA_QUERY])
        print(f"\nSaved CSV -> {args.csv}")

if __name__ == "__main__":
    main()
