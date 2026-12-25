FROM python:3.11-slim

WORKDIR /app

# Prevent Python from writing .pyc files, enable unbuffered logging, and cap
# BLAS/OpenMP thread pools to keep RAM low on Render's 512 MB plan.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

# Install runtime system dependencies for OpenCV, MediaPipe, and Whisper (ffmpeg)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    && rm -rf /var/lib/apt/lists/*

# Copy and install Python requirements
COPY requirements.txt .

# Install CPU-only PyTorch first so pip doesn't pull ~1.5+ GB of unused CUDA
# wheels when installing requirements.txt (Render Free has no GPU).
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch==2.3.1 --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple && \
    pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY . .

# Explicitly default PORT to 10000 if Render's $PORT isn't passed during local tests.
# Use exec so uvicorn receives SIGTERM directly for graceful shutdowns, and keep
# --workers 1 to stay within Render's 512 MB RAM tier.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1"]