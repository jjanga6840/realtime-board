"""📋 실시간 협업 보드 (보드 전용 독립 앱) — 자동 테스트 (unittest).

실행 (프로젝트 루트에서):
    python -m unittest tests.test_board -v
    python -m unittest discover -s tests -p "test_*.py"

이 테스트는 app.py 서버를 임시 포트 + 임시 데이터 폴더(BOARD_DATA_FILE / BOARD_UPLOAD_DIR)로
실제로 띄워 REST API 와 Socket.IO 실시간 전파를 검증한다.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

import requests
import socketio

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 1×1 투명 PNG
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
TINY_PNG_URL = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode()
PIN = "2468"
T1 = "token-owner-1111111111"
T2 = "token-other-2222222222"
T3 = "token-third-3333333333"
VIEWER_TOKEN = "token-viewer-4444444444"


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_until(fn, timeout=8.0, interval=0.03):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(interval)
    return None


class BoardTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="qrr_board_test_")
        cls.data_file = os.path.join(cls.tmpdir, "data", "boards.json")
        cls.upload_dir = os.path.join(cls.tmpdir, "data", "uploads")
        cls.port = _free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        env = dict(os.environ, PORT=str(cls.port), PYTHONUNBUFFERED="1",
                   BOARD_DATA_FILE=cls.data_file, BOARD_UPLOAD_DIR=cls.upload_dir)
        cls.log_path = os.path.join(cls.tmpdir, "server.log")
        cls.log = open(cls.log_path, "w")
        cls.proc = subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env,
                                    stdout=cls.log, stderr=subprocess.STDOUT)

        def healthy():
            try:
                r = requests.get(cls.base + "/healthz", timeout=1)
                return r.status_code == 200 and r.json().get("ok") is True
            except Exception:
                return False

        if not wait_until(healthy, timeout=20):
            cls.proc.terminate()
            raise RuntimeError("test server did not start:\n" + open(cls.log_path).read()[-3000:])

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except Exception:
            cls.proc.kill()
        try:
            cls.log.close()
        except Exception:
            pass
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    # --------------------------------------------------------------- helpers
    def create_board(self, title="테스트 보드", pin=PIN, **kw):
        body = {"title": title, "pin": pin, "layout": "wall", "theme": "sunrise"}
        body.update(kw)
        r = requests.post(self.base + "/board/api/boards", json=body, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertTrue(d["ok"])
        return d["id"]

    def post(self, bid, token=T1, **kwargs):
        body = {"token": token, "text": "안녕하세요", "color": "yellow", "author": "철수"}
        body.update(kwargs)
        return requests.post(f"{self.base}/board/api/boards/{bid}/posts", json=body, timeout=5)

    def board_state(self, bid, token=""):
        url = f"{self.base}/board/api/boards/{bid}"
        if token:
            url += "?token=" + token
        r = requests.get(url, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["board"]

    def settings(self, bid, pin=PIN, **kw):
        body = {"pin": pin}
        body.update(kw)
        return requests.post(f"{self.base}/board/api/boards/{bid}/settings", json=body, timeout=5)

    # --------------------------------------------------------------- 00 독립 앱 화면/상태
    def test_00_standalone_pages_and_health(self):
        r = requests.get(self.base + "/healthz", timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json().get("app"), "realtime-board")

        # 루트는 보드 목록으로 보낸다
        root = requests.get(self.base + "/", timeout=5, allow_redirects=False)
        self.assertIn(root.status_code, (301, 302, 303, 307, 308))
        self.assertTrue(root.headers.get("Location", "").startswith("/board"))
        self.assertEqual(requests.get(self.base + "/", timeout=5).status_code, 200)

        # 게임/방/무대 라우트는 없다
        for path in ("/host", "/screen", "/play?room=4829", "/api/config", "/api/stats"):
            rr = requests.get(self.base + path, timeout=5)
            self.assertEqual(rr.status_code, 404, path)

        # 보드 목록·보드 화면에 게임 링크·문구가 없다
        listed = requests.get(self.base + "/board", timeout=5)
        self.assertEqual(listed.status_code, 200)
        for banned in ("/host", "/play", "QR 레크리에이션", "🎮"):
            self.assertNotIn(banned, listed.text)
        self.assertNotIn("/host", requests.get(self.base + "/board/doesnotexist", timeout=5).text)

        rr = requests.get(self.base + "/api/qr.svg?data=https%3A%2F%2Fexample.com%2Fboard", timeout=5)
        self.assertEqual(rr.status_code, 200)
        self.assertIn("image/svg+xml", rr.headers.get("Content-Type", ""))
        self.assertEqual(requests.get(self.base + "/api/qr.svg", timeout=5).status_code, 400)

        # 게임 모듈이 프로젝트에 존재하지 않는다
        self.assertFalse(os.path.exists(os.path.join(ROOT, "games")))

    # --------------------------------------------------------------- 01 목록/생성 검증
    def test_01_board_list_and_create_validation(self):
        r = requests.get(self.base + "/board", timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertIn("새 보드 만들기", r.text)
        self.assertIn("board.css", r.text)
        self.assertIn("board_list.js", r.text)

        r404 = requests.get(self.base + "/board/doesnotexist", timeout=5)
        self.assertEqual(r404.status_code, 404)
        self.assertIn("보드를 찾을 수 없어요", r404.text)

        bad = [
            ({}, "title_required"),
            ({"title": "가" * 61, "pin": PIN}, "title_too_long"),
            ({"title": "보드", "pin": PIN, "layout": "grid"}, "invalid_layout"),
            ({"title": "보드", "pin": PIN, "theme": "rainbow"}, "invalid_theme"),
            ({"title": "보드", "pin": "12"}, "invalid_pin"),
            ({"title": "보드", "pin": "abcd"}, "invalid_pin"),
            ({"title": "보드", "pin": ""}, "invalid_pin"),
            ({"title": "시발보드", "pin": PIN}, "profanity"),
            ({"title": "보드", "pin": PIN, "desc": "fuck this"}, "profanity"),
            ({"title": "보드", "pin": PIN, "columns": ["", "  "]}, "invalid_columns"),
        ]
        for body, code in bad:
            rr = requests.post(self.base + "/board/api/boards", json=body, timeout=5)
            self.assertEqual(rr.status_code, 400, (body, rr.text))
            self.assertEqual(rr.json().get("error"), code, (body, rr.text))

        # 무료 3개 제한 없음: 4개 이상 연달아 생성해도 모두 성공
        ids = [self.create_board(title=f"보드 {i}", pin=PIN) for i in range(4)]
        self.assertEqual(len(set(ids)), 4)
        for bid in ids:
            self.assertRegex(bid, r"^[a-f0-9]{8}$")

        lst = requests.get(self.base + "/board/api/boards", timeout=5).json()
        self.assertTrue(lst["ok"])
        listed = {b["id"]: b for b in lst["boards"]}
        self.assertIn(ids[0], listed)
        self.assertEqual(listed[ids[0]]["postCount"], 0)
        self.assertNotIn("pinHash", json.dumps(lst))

        page = requests.get(f"{self.base}/board/{ids[0]}", timeout=5)
        self.assertEqual(page.status_code, 200)
        self.assertIn(ids[0], page.text)
        self.assertIn("board.js", page.text)

        st = self.board_state(ids[0])
        self.assertEqual(st["id"], ids[0])
        self.assertEqual(st["layout"], "wall")
        self.assertEqual(st["posts"], [])
        self.assertEqual(st["columns"], ["아이디어", "질문", "공유"])
        self.assertFalse(st["locked"])
        self.assertFalse(st["approval"])

    # --------------------------------------------------------------- 02 글 작성 검증
    def test_02_post_create_and_validation(self):
        bid = self.create_board(title="글 검증")
        url = f"{self.base}/board/api/boards/{bid}/posts"

        r = requests.post(url, json={"text": "토큰 없음"}, timeout=5)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "token_required")

        cases = [
            ({"token": T1, "text": "   "}, "empty"),
            ({"token": T1, "text": "가" * 501}, "text_too_long"),
            ({"token": T1, "text": "안녕", "color": "rainbow"}, "invalid_color"),
            ({"token": T1, "text": "시발 진짜"}, "profanity"),
            ({"token": T1, "text": "hello", "author": "fuckyou"}, "profanity"),
            ({"token": T1, "text": "안녕", "section": "없는섹션"}, "invalid_section"),
            ({"token": T1, "text": "안녕", "image": "data:text/html;base64,PGgxPmhpPC9oMT4="}, "invalid_image"),
        ]
        for body, code in cases:
            rr = requests.post(url, json=body, timeout=5)
            self.assertEqual(rr.status_code, 400, (body, rr.text))
            self.assertEqual(rr.json()["error"], code, (body, rr.text))

        # 정상 글 (이름 비움 → 익명)
        r1 = self.post(bid, token=T1, text="첫 번째 글", color="pink", author="", section="")
        self.assertEqual(r1.status_code, 200, r1.text)
        p1 = r1.json()["post"]
        self.assertEqual(p1["author"], "익명")
        self.assertEqual(p1["color"], "pink")
        self.assertEqual(p1["section"], "아이디어")  # 기본 섹션 = 첫 열
        self.assertTrue(p1["mine"])
        self.assertTrue(p1["canEdit"])
        self.assertTrue(p1["approved"])

        # 색상 6종 모두 허용 + 섹션 지정
        for i, color in enumerate(["yellow", "pink", "mint", "sky", "lavender", "orange"]):
            rr = self.post(bid, token=T1, text=f"색 {color}", color=color, author="영희", section="질문")
            self.assertEqual(rr.status_code, 200, rr.text)
            self.assertEqual(rr.json()["post"]["color"], color)
            self.assertEqual(rr.json()["post"]["section"], "질문")

        st = self.board_state(bid, token=T1)
        self.assertEqual(st["postCount"], 7)
        self.assertEqual([p["text"] for p in st["posts"]][0], "첫 번째 글")
        self.assertTrue(all(p["mine"] for p in st["posts"]))
        # 다른 토큰에게는 내 글로 보이지 않는다
        st2 = self.board_state(bid, token=T2)
        self.assertTrue(all(not p["mine"] and not p["canEdit"] for p in st2["posts"]))
        # 줄바꿈 살림 + 앞뒤 공백 정리
        r_multi = self.post(bid, token=T1, text="  첫 줄  \n\n\n\n둘째 줄  ")
        self.assertEqual(r_multi.json()["post"]["text"], "첫 줄\n\n둘째 줄")

    # --------------------------------------------------------------- 03 사진 첨부
    def test_03_image_upload_validation_and_cleanup(self):
        bid = self.create_board(title="사진 검증")
        r = self.post(bid, token=T1, text="사진 글", image=TINY_PNG_URL, imageW=640, imageH=480)
        self.assertEqual(r.status_code, 200, r.text)
        p = r.json()["post"]
        self.assertRegex(p["image"], r"^/board/media/[a-f0-9]{16}\.png$")
        self.assertEqual(p["imageW"], 640)
        self.assertEqual(p["imageH"], 480)

        img = requests.get(self.base + p["image"], timeout=5)
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img.content, TINY_PNG)
        self.assertIn("image/png", img.headers.get("Content-Type", ""))

        # 사진만 있는 글 허용
        r_only = self.post(bid, token=T1, text="", author="사진러", image=TINY_PNG_URL)
        self.assertEqual(r_only.status_code, 200, r_only.text)

        # 잘못된 data URL / 가짜 이미지 / 1.5MB 초과 / SVG 거부
        bad_big = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (1600 * 1024)).decode()
        bads = [
            ("data:image/svg+xml;base64," + base64.b64encode(b"<svg/>").decode(), "invalid_image"),
            ("data:image/png;base64," + base64.b64encode(b"not an image").decode(), "invalid_image"),
            ("not-a-data-url", "invalid_image"),
            (bad_big, "image_too_large"),
        ]
        for img_data, code in bads:
            rr = self.post(bid, token=T1, text="사진", image=img_data)
            self.assertEqual(rr.status_code, 400, rr.text[:300])
            self.assertEqual(rr.json()["error"], code)

        # 미디어 경로 조작 차단
        self.assertEqual(requests.get(self.base + "/board/media/..%2Fboards.json", timeout=5).status_code, 404)
        self.assertEqual(requests.get(self.base + "/board/media/zzzz.png", timeout=5).status_code, 404)

        # 글 삭제 시 사진 파일도 정리
        rd = requests.post(f"{self.base}/board/api/boards/{bid}/posts/{p['id']}/delete", json={"token": T1}, timeout=5)
        self.assertEqual(rd.status_code, 200)
        self.assertEqual(requests.get(self.base + p["image"], timeout=5).status_code, 404)

    # --------------------------------------------------------------- 04 반응 토글
    def test_04_reactions_toggle(self):
        bid = self.create_board(title="반응")
        post = self.post(bid, token=T1).json()["post"]
        pid = post["id"]
        url = f"{self.base}/board/api/boards/{bid}/posts/{pid}/react"

        r = requests.post(url, json={"token": T1, "reaction": "bogus"}, timeout=5)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "invalid_reaction")
        r = requests.post(url, json={"token": "", "reaction": "heart"}, timeout=5)
        self.assertEqual(r.status_code, 400)

        r = requests.post(url, json={"token": T1, "reaction": "heart"}, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["action"], "added")
        self.assertEqual(d["reactions"]["heart"], 1)
        self.assertEqual(d["myReactions"], ["heart"])

        # 같은 토큰으로 다시 → 토글 해제
        r = requests.post(url, json={"token": T1, "reaction": "heart"}, timeout=5)
        self.assertEqual(r.json()["action"], "removed")
        self.assertEqual(r.json()["reactions"]["heart"], 0)
        self.assertEqual(r.json()["myReactions"], [])

        requests.post(url, json={"token": T1, "reaction": "heart"}, timeout=5)
        requests.post(url, json={"token": T2, "reaction": "heart"}, timeout=5)
        r = requests.post(url, json={"token": T2, "reaction": "clap"}, timeout=5)
        self.assertEqual(r.json()["reactions"], {"heart": 2, "like": 0, "clap": 1, "party": 0})
        self.assertEqual(sorted(r.json()["myReactions"]), ["clap", "heart"])

        st = self.board_state(bid, token=T1)
        p = st["posts"][0]
        self.assertEqual(p["reactions"]["heart"], 2)
        self.assertEqual(p["myReactions"], ["heart"])
        st_anon = self.board_state(bid)
        self.assertEqual(st_anon["posts"][0]["myReactions"], [])

        # 없는 글 / 승인 대기 글이 아닌 글
        r = requests.post(f"{self.base}/board/api/boards/{bid}/posts/nope/react", json={"token": T1, "reaction": "heart"}, timeout=5)
        self.assertEqual(r.status_code, 404)

    # --------------------------------------------------------------- 05 댓글
    def test_05_comments_create_and_delete(self):
        bid = self.create_board(title="댓글")
        pid = self.post(bid, token=T1).json()["post"]["id"]
        url = f"{self.base}/board/api/boards/{bid}/posts/{pid}/comments"

        r = requests.post(url, json={"token": T1, "text": ""}, timeout=5)
        self.assertEqual(r.status_code, 400)
        r = requests.post(url, json={"token": T1, "text": "가" * 201}, timeout=5)
        self.assertEqual(r.status_code, 400)
        r = requests.post(url, json={"token": T1, "text": "병신"}, timeout=5)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"], "profanity")

        c1 = requests.post(url, json={"token": T1, "text": "첫 댓글"}, timeout=5).json()
        self.assertTrue(c1["ok"])
        self.assertEqual(c1["comment"]["author"], "익명")
        self.assertTrue(c1["comment"]["mine"])
        self.assertEqual(c1["commentCount"], 1)

        c2 = requests.post(url, json={"token": T2, "text": "둘째 댓글", "author": "영희"}, timeout=5).json()
        self.assertEqual(c2["comment"]["author"], "영희")
        self.assertEqual(c2["commentCount"], 2)

        # 남의 댓글은 못 지움
        r = requests.post(f"{self.base}/board/api/boards/{bid}/comments/{c2['comment']['id']}/delete", json={"token": T1}, timeout=5)
        self.assertEqual(r.status_code, 403)
        # 본인 삭제 가능
        r = requests.post(f"{self.base}/board/api/boards/{bid}/comments/{c2['comment']['id']}/delete", json={"token": T2}, timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["commentCount"], 1)
        # 호스트는 남의 댓글도 삭제 가능 (틀린 PIN은 거부)
        r = requests.post(f"{self.base}/board/api/boards/{bid}/comments/{c1['comment']['id']}/delete", json={"token": T2, "pin": "0000"}, timeout=5)
        self.assertEqual(r.status_code, 403)
        r = requests.post(f"{self.base}/board/api/boards/{bid}/comments/{c1['comment']['id']}/delete", json={"pin": PIN}, timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["commentCount"], 0)

        st = self.board_state(bid, token=T1)
        self.assertEqual(st["posts"][0]["comments"], [])
        self.assertEqual(st["posts"][0]["commentCount"], 0)

    # --------------------------------------------------------------- 06 수정·삭제 권한
    def test_06_edit_and_delete_permissions(self):
        bid = self.create_board(title="권한")
        p = self.post(bid, token=T1, text="원래 글", color="yellow").json()["post"]
        pid = p["id"]
        edit_url = f"{self.base}/board/api/boards/{bid}/posts/{pid}/edit"
        del_url = f"{self.base}/board/api/boards/{bid}/posts/{pid}/delete"

        # 타인 수정/삭제 불가
        r = requests.post(edit_url, json={"token": T2, "text": "해킹"}, timeout=5)
        self.assertEqual(r.status_code, 403)
        r = requests.post(del_url, json={"token": T2}, timeout=5)
        self.assertEqual(r.status_code, 403)
        r = requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid}/pin", json={"pin": "9999", "pinned": True}, timeout=5)
        self.assertEqual(r.status_code, 403)

        # 욕설/빈 글 수정 거부
        self.assertEqual(requests.post(edit_url, json={"token": T1, "text": "씨발"}, timeout=5).status_code, 400)
        self.assertEqual(requests.post(edit_url, json={"token": T1, "text": "   "}, timeout=5).status_code, 400)
        self.assertEqual(requests.post(edit_url, json={"token": T1, "text": "ok", "color": "nope"}, timeout=5).status_code, 400)

        # 본인 수정 성공
        r = requests.post(edit_url, json={"token": T1, "text": "수정한 글", "color": "mint", "section": "공유"}, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["post"]["text"], "수정한 글")
        self.assertEqual(r.json()["post"]["color"], "mint")
        self.assertEqual(r.json()["post"]["section"], "공유")

        # 호스트 수정 성공
        r = requests.post(edit_url, json={"pin": PIN, "text": "호스트가 고친 글"}, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["post"]["text"], "호스트가 고친 글")

        # 호스트 고정 토글
        r = requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid}/pin", json={"pin": PIN}, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["pinned"])
        self.assertTrue(self.board_state(bid)["posts"][0]["pinned"])
        r = requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid}/pin", json={"pin": PIN, "pinned": False}, timeout=5)
        self.assertFalse(r.json()["pinned"])

        # 호스트 삭제 (틀린 PIN 거부 → 맞는 PIN 성공)
        self.assertEqual(requests.post(del_url, json={"pin": "1111"}, timeout=5).status_code, 403)
        self.assertEqual(requests.post(del_url, json={"pin": PIN}, timeout=5).status_code, 200)
        self.assertEqual(self.board_state(bid)["posts"], [])

        # 본인 토큰 삭제 성공
        p2 = self.post(bid, token=T2, text="지울 글").json()["post"]
        r = requests.post(f"{self.base}/board/api/boards/{bid}/posts/{p2['id']}/delete", json={"token": T2}, timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.board_state(bid)["posts"], [])

    # --------------------------------------------------------------- 07 설정·레이아웃·잠금·승인
    def test_07_settings_layout_lock_approval(self):
        bid = self.create_board(title="설정", columns=["하나", "둘"])

        # 권한
        self.assertEqual(self.settings(bid, pin="0000", layout="timeline").status_code, 403)
        self.assertEqual(self.settings(bid, layout="bogus").status_code, 400)
        self.assertEqual(self.settings(bid, theme="rainbow").status_code, 400)
        self.assertEqual(self.settings(bid, title="").status_code, 400)
        self.assertEqual(self.settings(bid, title="시발").status_code, 400)
        self.assertEqual(self.settings(bid, columns=["", " "]).status_code, 400)
        self.assertEqual(self.settings(bid, newPin="ab").status_code, 400)

        # 레이아웃 3종 전환
        for layout in ("columns", "timeline", "wall"):
            r = self.settings(bid, layout=layout)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["board"]["layout"], layout)
            self.assertEqual(self.board_state(bid)["layout"], layout)

        # 제목·설명·테마·섹션 변경
        r = self.settings(bid, title="새 제목", desc="새 설명", theme="night", columns=["A", "B", "C"])
        self.assertEqual(r.status_code, 200, r.text)
        st = self.board_state(bid)
        self.assertEqual((st["title"], st["desc"], st["theme"], st["columns"]), ("새 제목", "새 설명", "night", ["A", "B", "C"]))

        # 작성 잠금
        self.assertTrue(self.settings(bid, locked=True).json()["board"]["locked"])
        r = self.post(bid, token=T1, text="잠금 중 글")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["error"], "locked")
        self.assertFalse(self.settings(bid, locked=False).json()["board"]["locked"])
        self.assertEqual(self.post(bid, token=T1, text="잠금 해제 후 글").status_code, 200)

        # 승인 모드
        self.assertTrue(self.settings(bid, approval=True).json()["board"]["approval"])
        r = self.post(bid, token=T2, text="승인 대기 글", author="민수")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["pending"])
        pending_id = r.json()["post"]["id"]
        st_public = self.board_state(bid)
        self.assertFalse(any(p["text"] == "승인 대기 글" for p in st_public["posts"]))
        self.assertEqual(st_public["postCount"], 1)

        # 승인 대기 글은 반응/댓글 불가
        self.assertEqual(requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pending_id}/react", json={"token": T1, "reaction": "heart"}, timeout=5).status_code, 404)
        # 승인: 틀린 PIN 거부, 맞는 PIN 성공
        self.assertEqual(requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pending_id}/approve", json={"pin": "0000"}, timeout=5).status_code, 403)
        r = requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pending_id}/approve", json={"pin": PIN}, timeout=5)
        self.assertEqual(r.status_code, 200, r.text)
        st_public = self.board_state(bid)
        approved = [p for p in st_public["posts"] if p["id"] == pending_id]
        self.assertEqual(len(approved), 1)
        self.assertTrue(approved[0]["approved"])
        self.assertEqual(st_public["postCount"], 2)

        # 승인 대기 → 거절(삭제)
        r2 = self.post(bid, token=T2, text="거절될 글")
        self.assertTrue(r2.json()["pending"])
        pid2 = r2.json()["post"]["id"]
        self.assertEqual(requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid2}/delete", json={"pin": PIN}, timeout=5).status_code, 200)
        self.assertEqual(self.board_state(bid)["postCount"], 2)

        # PIN 변경 후 이전 PIN 거부, 새 PIN 허용
        self.assertEqual(self.settings(bid, newPin="13579").status_code, 200)
        self.assertEqual(self.settings(bid, pin=PIN, layout="timeline").status_code, 403)
        self.assertEqual(self.settings(bid, pin="13579", layout="timeline").status_code, 200)

    # --------------------------------------------------------------- 08 전체 삭제·내보내기·보드 삭제
    def test_08_clear_export_delete(self):
        bid = self.create_board(title="내보내기 보드")
        p1 = self.post(bid, token=T1, text="첫 글, 쉼표 포함", author="철수", color="sky", image=TINY_PNG_URL).json()["post"]
        p2 = self.post(bid, token=T1, text="둘째 글 \"따옴표\"", author="영희", color="mint", section="질문").json()["post"]
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{p1['id']}/comments", json={"token": T2, "text": "좋아요!", "author": "민수"}, timeout=5)
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{p1['id']}/react", json={"token": T2, "reaction": "heart"}, timeout=5)
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{p1['id']}/pin", json={"pin": PIN, "pinned": True}, timeout=5)

        # 내보내기: PIN 없으면 거부
        self.assertEqual(requests.get(f"{self.base}/board/api/boards/{bid}/export?format=json", timeout=5).status_code, 403)
        self.assertEqual(requests.get(f"{self.base}/board/api/boards/{bid}/export?format=json&pin=0000", timeout=5).status_code, 403)
        self.assertEqual(requests.get(f"{self.base}/board/api/boards/{bid}/export?format=xml&pin={PIN}", timeout=5).status_code, 400)

        rj = requests.get(f"{self.base}/board/api/boards/{bid}/export?format=json&pin={PIN}", timeout=5)
        self.assertEqual(rj.status_code, 200)
        self.assertIn("attachment", rj.headers.get("Content-Disposition", ""))
        doc = rj.json()
        self.assertEqual(doc["board"]["id"], bid)
        self.assertNotIn("pinHash", json.dumps(doc))
        self.assertEqual(len(doc["posts"]), 2)
        row = [x for x in doc["posts"] if x["id"] == p1["id"]][0]
        self.assertEqual(row["reactions"]["heart"], 1)
        self.assertEqual(row["comments"][0]["text"], "좋아요!")
        self.assertTrue(row["pinned"])
        self.assertTrue(row["image"].startswith("http") and row["image"].endswith(p1["image"]))

        rc = requests.get(f"{self.base}/board/api/boards/{bid}/export?format=csv&pin={PIN}", timeout=5)
        self.assertEqual(rc.status_code, 200)
        self.assertIn("text/csv", rc.headers.get("Content-Type", ""))
        self.assertTrue(rc.text.startswith("\ufeff"))
        rows = list(csv.reader(io.StringIO(rc.text.lstrip("\ufeff"))))
        self.assertEqual(rows[0][:5], ["번호", "작성시간(KST)", "작성자", "섹션", "내용"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][4], "첫 글, 쉼표 포함")
        self.assertEqual(rows[1][6], "Y")  # 고정
        self.assertIn("민수: 좋아요!", rows[1][10])

        # 전체 삭제: PIN 필요
        self.assertEqual(requests.post(f"{self.base}/board/api/boards/{bid}/clear", json={"pin": "0000"}, timeout=5).status_code, 403)
        r = requests.post(f"{self.base}/board/api/boards/{bid}/clear", json={"pin": PIN}, timeout=5)
        self.assertEqual(r.status_code, 200)
        st = self.board_state(bid)
        self.assertEqual(st["posts"], [])
        self.assertEqual(st["postCount"], 0)
        self.assertEqual(requests.get(self.base + p1["image"], timeout=5).status_code, 404)  # 사진도 정리
        self.assertEqual(st["title"], "내보내기 보드")  # 보드 설정은 유지

        # 보드 삭제
        self.assertEqual(requests.delete(f"{self.base}/board/api/boards/{bid}", json={"pin": "0000"}, timeout=5).status_code, 403)
        self.assertEqual(requests.delete(f"{self.base}/board/api/boards/{bid}", json={"pin": PIN}, timeout=5).status_code, 200)
        self.assertEqual(requests.get(f"{self.base}/board/api/boards/{bid}", timeout=5).status_code, 404)
        self.assertEqual(requests.get(f"{self.base}/board/{bid}", timeout=5).status_code, 404)

    # --------------------------------------------------------------- 09 Socket.IO 실시간 전파
    def test_09_socketio_realtime(self):
        bid = self.create_board(title="실시간", pin=PIN)
        created = {}

        def make_client(name):
            c = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
            events = []
            for ev in ("board:post", "board:pending", "board:post_updated", "board:post_pinned", "board:post_deleted",
                       "board:reaction", "board:comment", "board:comment_deleted", "board:settings", "board:cleared",
                       "board:deleted", "board:presence"):
                c.on(ev, (lambda ev_name: (lambda data: events.append((ev_name, data))))(ev))
            c.connect(self.base, transports=["polling"], wait_timeout=10)
            created[name] = (c, events)
            return c, events

        def find(events, ev, pred=None):
            for name, data in events:
                if name == ev and (pred is None or pred(data)):
                    return data
            return None

        viewer, v_events = make_client("viewer")
        res = viewer.call("board:join", {"boardId": bid, "token": VIEWER_TOKEN, "pin": ""}, timeout=10)
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["host"])
        self.assertEqual(res["board"]["posts"], [])
        self.assertEqual(res["board"]["readerKey"], res["board"]["readerKey"])
        self.assertTrue(len(res["board"]["readerKey"]) >= 16)
        self.assertGreaterEqual(res["board"]["online"], 1)

        viewer2, v2_events = make_client("viewer2")
        res2 = viewer2.call("board:join", {"boardId": bid, "token": "token-viewer2-5555555555", "pin": ""}, timeout=10)
        self.assertTrue(res2["ok"])
        self.assertTrue(wait_until(lambda: find(v_events, "board:presence", lambda d: d["count"] >= 2), timeout=5),
                        "접속 인원 실시간 증가")

        # 호스트로 입장 (PIN)
        hostc, h_events = make_client("host")
        bad = hostc.call("board:join", {"boardId": bid, "token": "token-host-6666666666", "pin": "0000"}, timeout=10)
        self.assertTrue(bad["ok"])
        self.assertFalse(bad["host"])
        hres = hostc.call("board:join", {"boardId": bid, "token": "token-host-6666666666", "pin": PIN}, timeout=10)
        self.assertTrue(hres["ok"])
        self.assertTrue(hres["host"])
        self.assertTrue(hres["board"]["host"])

        # 1) 새 글 → 뷰어 socket 에 board:post 수신
        r = self.post(bid, token=T1, text="실시간 글", author="철수", color="pink")
        pid = r.json()["post"]["id"]
        ev = wait_until(lambda: find(v_events, "board:post", lambda d: d["post"]["id"] == pid), timeout=5)
        self.assertIsNotNone(ev, "board:post 이벤트 수신")
        self.assertEqual(ev["post"]["text"], "실시간 글")
        self.assertEqual(ev["post"]["color"], "pink")
        self.assertEqual(ev["post"]["author"], "철수")
        self.assertTrue(ev["actorKey"])

        # 2) 댓글 → 실시간
        rc = requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid}/comments", json={"token": VIEWER_TOKEN, "text": "댓글이다", "author": "뷰어"}, timeout=5)
        cid = rc.json()["comment"]["id"]
        ev = wait_until(lambda: find(v_events, "board:comment", lambda d: d["comment"]["id"] == cid), timeout=5)
        self.assertIsNotNone(ev, "board:comment 이벤트 수신")
        self.assertEqual(ev["comment"]["text"], "댓글이다")
        self.assertEqual(ev["commentCount"], 1)

        # 3) 반응 토글 → 실시간
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid}/react", json={"token": VIEWER_TOKEN, "reaction": "heart"}, timeout=5)
        ev = wait_until(lambda: find(v_events, "board:reaction", lambda d: d["postId"] == pid), timeout=5)
        self.assertIsNotNone(ev, "board:reaction 이벤트 수신")
        self.assertEqual(ev["action"], "added")
        self.assertEqual(ev["reactions"]["heart"], 1)

        # 4) 고정 → 실시간
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid}/pin", json={"pin": PIN, "pinned": True}, timeout=5)
        ev = wait_until(lambda: find(v_events, "board:post_pinned", lambda d: d["postId"] == pid), timeout=5)
        self.assertIsNotNone(ev, "board:post_pinned 이벤트 수신")
        self.assertTrue(ev["pinned"])

        # 5) 수정 → 실시간
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pid}/edit", json={"token": T1, "text": "고친 실시간 글", "color": "sky"}, timeout=5)
        ev = wait_until(lambda: find(v_events, "board:post_updated", lambda d: d["postId"] == pid), timeout=5)
        self.assertIsNotNone(ev, "board:post_updated 이벤트 수신")
        self.assertEqual(ev["text"], "고친 실시간 글")
        self.assertEqual(ev["color"], "sky")

        # 6) 설정(레이아웃/승인 모드) → 실시간
        self.settings(bid, layout="timeline", approval=True)
        ev = wait_until(lambda: find(v_events, "board:settings", lambda d: d["layout"] == "timeline"), timeout=5)
        self.assertIsNotNone(ev, "board:settings 이벤트 수신")
        self.assertTrue(ev["approval"])

        # 7) 승인 모드 새 글 → 호스트에게만 board:pending, 뷰어에게는 안 감
        rp = self.post(bid, token=T2, text="승인 대기 실시간", author="민수")
        pending_id = rp.json()["post"]["id"]
        evp = wait_until(lambda: find(h_events, "board:pending", lambda d: d["post"]["id"] == pending_id), timeout=5)
        self.assertIsNotNone(evp, "호스트 board:pending 수신")
        self.assertFalse(evp["post"]["approved"])
        time.sleep(0.3)
        self.assertIsNone(find(v_events, "board:pending"))
        self.assertIsNone(find(v_events, "board:post", lambda d: d["post"]["id"] == pending_id))

        # 호스트 스냅샷에는 대기 글이 보인다
        hsnap = hostc.call("board:join", {"boardId": bid, "token": "token-host-6666666666", "pin": PIN}, timeout=10)
        self.assertTrue(any(p["id"] == pending_id and not p["approved"] for p in hsnap["board"]["posts"]))
        self.assertEqual(hsnap["board"]["pendingCount"], 1)

        # 8) 승인 → 모두에게 board:post
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pending_id}/approve", json={"pin": PIN}, timeout=5)
        ev = wait_until(lambda: find(v_events, "board:post", lambda d: d["post"]["id"] == pending_id), timeout=5)
        self.assertIsNotNone(ev, "승인 후 board:post 수신")
        self.assertTrue(ev["post"]["approved"])

        # 9) 삭제 → 실시간
        requests.post(f"{self.base}/board/api/boards/{bid}/posts/{pending_id}/delete", json={"pin": PIN}, timeout=5)
        ev = wait_until(lambda: find(v_events, "board:post_deleted", lambda d: d["postId"] == pending_id), timeout=5)
        self.assertIsNotNone(ev, "board:post_deleted 이벤트 수신")

        # 10) 전체 삭제 → 실시간
        requests.post(f"{self.base}/board/api/boards/{bid}/clear", json={"pin": PIN}, timeout=5)
        ev = wait_until(lambda: find(v_events, "board:cleared"), timeout=5)
        self.assertIsNotNone(ev, "board:cleared 이벤트 수신")

        # 11) 접속자 한 명 나가면 presence 감소
        count_before = [d["count"] for n, d in v2_events if n == "board:presence"][-1]
        hostc.disconnect()
        viewer.disconnect()
        ok = wait_until(lambda: any(d["count"] < count_before for n, d in v2_events if n == "board:presence"), timeout=5)
        self.assertTrue(ok, "접속자 감소 presence 이벤트")
        viewer2.disconnect()

        # 12) 삭제된 보드에 join → 실패 응답
        c = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
        c.connect(self.base, transports=["polling"], wait_timeout=10)
        res = c.call("board:join", {"boardId": "nope0000", "token": T1, "pin": ""}, timeout=10)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "not_found")
        c.disconnect()
        _ = created

    # --------------------------------------------------------------- 10 파일 저장·PIN 해시
    def test_10_file_persistence_and_pin_hashing(self):
        bid = self.create_board(title="저장 확인", pin="97531")
        self.post(bid, token=T1, text="파일에 저장될 글")
        with open(self.data_file, "r", encoding="utf-8") as f:
            raw = f.read()
        doc = json.loads(raw)
        ids = [b["id"] for b in doc["boards"]]
        self.assertIn(bid, ids)
        b = [x for x in doc["boards"] if x["id"] == bid][0]
        self.assertTrue(b["pinHash"])
        self.assertNotIn("97531", raw)  # PIN 원문은 저장하지 않는다
        self.assertNotIn(T1, raw)       # 브라우저 토큰 원문도 저장하지 않는다
        self.assertTrue(b["posts"][0]["ownerHash"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
