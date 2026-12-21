"""외부 CDN 없이 서버에서 QR 코드 SVG를 직접 생성한다 (qrcode 패키지의 QR 행렬 사용)."""
from __future__ import annotations

from functools import lru_cache
from xml.sax.saxutils import escape

import qrcode


@lru_cache(maxsize=64)
def make_qr_svg(data: str, dark: str = "#0b1024", light: str = "#ffffff", border: int = 3) -> str:
    """data 문자열을 담은 SVG QR 코드 문자열을 돌려준다."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=border,
    )
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)

    # 검은 모듈을 가로로 이어 그려 path 하나로 합친다.
    parts = []
    for y, row in enumerate(matrix):
        x = 0
        while x < n:
            if row[x]:
                x0 = x
                while x < n and row[x]:
                    x += 1
                parts.append(f"M{x0} {y}h{x - x0}v1h-{x - x0}z")
            else:
                x += 1
    path = "".join(parts)
    label = escape(data)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
        f'width="100%" height="100%" shape-rendering="crispEdges" role="img" aria-label="QR code">'
        f'<title>{label}</title>'
        f'<rect width="{n}" height="{n}" fill="{light}"/>'
        f'<path d="{path}" fill="{dark}"/>'
        f"</svg>"
    )
