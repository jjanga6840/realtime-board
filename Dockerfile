# 📋 실시간 협업 보드 — 클라우드(Railway / Docker) 배포용
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=3000

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 보드 데이터는 JSON 파일(data/boards.json)과 data/uploads/ 에 저장된다.
# 무료 티어의 컨테이너 파일시스템은 영구적이지 않으므로 재시작·재배포 시 초기화될 수 있다.
# (실시간 접속자 수를 세는 메모리 상태가 있으므로 워커는 반드시 1개, threads 로 동시 처리)
EXPOSE 3000
CMD ["sh", "-c", "exec gunicorn --worker-class gthread --workers 1 --threads 128 --timeout 120 --bind 0.0.0.0:${PORT:-3000} app:app"]
