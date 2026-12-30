# 对应课程：第 74 课（容器化、非 root 运行、密钥不进镜像）
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPSAGENT_DATA_DIR=/data
WORKDIR /app
RUN groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --no-create-home agent \
    && mkdir -p /data && chown 10001:10001 /data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY opsagent ./opsagent
COPY --from=web /web/dist ./web/dist
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "opsagent.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
