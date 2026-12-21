"""공유 URL(QR에 넣을 주소) 계산 유틸.

우선순위
1. 환경변수 PUBLIC_URL 이 있으면 그 주소를 사용 (예: https://my-app.onrender.com)
2. 요청 헤더 기준 공개 주소 (Render/Railway 같은 리버스 프록시 뒤에서 X-Forwarded-Proto / X-Forwarded-Host 자동 인식)
3. 로컬(localhost / 127.0.0.1)에서 실행 중이면 같은 와이파이의 폰이 접속할 수 있게 LAN IP 로 자동 치환
"""
from __future__ import annotations

import os
import socket
from urllib.parse import urlsplit


def detect_lan_ip() -> str:
    """이 컴퓨터의 와이파이/LAN IP 주소를 추정한다."""
    ip = ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # 실제로 패킷을 보내지는 않고, 나가는 인터페이스의 IP만 확인
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
    except Exception:
        ip = ""
    if not ip or ip.startswith("127.") or ip == "0.0.0.0":
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            ip = "127.0.0.1"
    return ip


def _is_local_hostname(hostname: str) -> bool:
    h = (hostname or "").strip("[]").lower()
    return h in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or h.endswith(".localhost")


def get_public_origin(request) -> str:
    """요청 기준으로 QR/참가 링크에 들어갈 origin(https://xxx)을 계산한다."""
    public = (os.environ.get("PUBLIC_URL") or "").strip().rstrip("/")
    if public:
        return public

    # ProxyFix 가 적용되어 있으면 request.host / request.scheme 이 X-Forwarded-* 값을 반영한다.
    host = request.host or "localhost"
    scheme = (request.scheme or "http").split(",")[0].strip()
    parts = urlsplit("//" + host)
    hostname = parts.hostname or "localhost"
    port = parts.port

    if _is_local_hostname(hostname):
        lan = detect_lan_ip()
        authority = lan if not port or port in (80, 443) else f"{lan}:{port}"
        return f"http://{authority}"

    return f"{scheme}://{host}"

