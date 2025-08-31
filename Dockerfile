# ベースイメージ（NVIDIA CUDA対応のPythonイメージを使用）
FROM nvidia/cuda:12.2.0-base-ubuntu22.04

# 必要なパッケージのインストール
RUN apt-get update && apt-get install -y \
    python3 \
    python3-pip \
    openssh-client \
    && rm -rf /var/lib/apt/lists/*

# Paramikoと依存パッケージ
RUN pip3 install --no-cache-dir paramiko

WORKDIR /app
COPY gpu_scout.py /app/

CMD ["python3", "gpu_scout.py"]
