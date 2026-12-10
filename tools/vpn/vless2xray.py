#!/usr/bin/env python3
"""Сборка конфига Xray (SOCKS-вход на localhost) из ссылки vless://.

Ссылка вводится скрыто и нигде не печатается.
Пример: sudo python3 vless2xray.py --port 1080
"""
import argparse
import getpass
import json
import os
import sys
from urllib.parse import parse_qs, unquote, urlsplit


def parse(link: str) -> dict:
    u = urlsplit(link.strip())
    if u.scheme != "vless" or not u.username or not u.hostname:
        sys.exit("Это не ссылка vless://")
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    net = q.get("type", "tcp")
    sec = q.get("security", "none")

    user = {"id": unquote(u.username), "encryption": q.get("encryption", "none")}
    if q.get("flow"):
        user["flow"] = q["flow"]

    stream = {"network": net, "security": sec}
    sni = q.get("sni") or q.get("host") or u.hostname
    fp = q.get("fp", "chrome")
    if sec == "tls":
        tls = {"serverName": sni, "fingerprint": fp}
        if q.get("alpn"):
            tls["alpn"] = unquote(q["alpn"]).split(",")
        stream["tlsSettings"] = tls
    elif sec == "reality":
        stream["realitySettings"] = {
            "serverName": sni, "fingerprint": fp,
            "publicKey": q.get("pbk", ""), "shortId": q.get("sid", ""),
            "spiderX": unquote(q.get("spx", "")),
        }
    path = unquote(q.get("path", "/"))
    host = q.get("host", "")
    if net == "ws":
        stream["wsSettings"] = {"path": path, "host": host}
    elif net in ("xhttp", "splithttp"):
        stream["network"] = "xhttp"
        stream["xhttpSettings"] = {"path": path, "host": host, "mode": q.get("mode", "auto")}
    elif net == "grpc":
        stream["grpcSettings"] = {"serviceName": unquote(q.get("serviceName", ""))}
    elif net != "tcp":
        sys.exit(f"Транспорт {net} не поддержан — возьми сервер WebSocket|TLS")

    return {
        "protocol": "vless", "tag": "proxy",
        "settings": {"vnext": [{"address": u.hostname, "port": u.port or 443, "users": [user]}]},
        "streamSettings": stream,
    }, f"{u.hostname}:{u.port or 443} {net}/{sec}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=1080)
    ap.add_argument("--out", default="/usr/local/etc/xray/config.json")
    a = ap.parse_args()

    link = getpass.getpass("Вставь ссылку vless:// (не отображается) и Enter: ")
    outbound, info = parse(link)
    cfg = {
        "log": {"loglevel": "warning"},
        "inbounds": [{
            "tag": "socks", "listen": "127.0.0.1", "port": a.port, "protocol": "socks",
            "settings": {"auth": "noauth", "udp": False},
        }],
        "outbounds": [outbound, {"protocol": "freedom", "tag": "direct"}],
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.chmod(a.out, 0o644)
    print(f"OK: {a.out} · сервер {info} · SOCKS 127.0.0.1:{a.port}")


if __name__ == "__main__":
    main()
