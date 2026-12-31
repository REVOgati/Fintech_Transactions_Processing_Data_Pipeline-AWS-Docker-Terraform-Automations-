# =============================================================================
# 1. Slim Base Image (Smaller Attack Surface & Faster Pulls)
# -----------------------------------------------------------------------------
# Using python:3.11-slim instead of python:3.11 cuts the image size from
# ~1GB down to ~130MB by stripping out unused compilers and OS tools.
# =============================================================================

FROM python:3.11-slim

# =============================================================================
# 2. Python Runtime Environment Optimizations
# -----------------------------------------------------------------------------
# PYTHONDONTWRITEBYTECODE=1 : Prevents Python from writing .pyc files to disk
#                           (unnecessary inside ephemeral containers).
# PYTHONUNBUFFERED=1        : Forces stdout/stderr to flush immediately so
#                           docker logs -f shows every print() in real time.
# PIP_NO_CACHE_DIR=1        : Stops pip from caching downloaded wheel files,
#                           keeping the final image layer smaller.
# =============================================================================

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Set the working directory inside the container
WORKDIR /app

# =============================================================================
# 3. Security Best Practice: Run as a Non-Root User
# -----------------------------------------------------------------------------
# Containers run as root by default. If an attacker exploits the app, running
# as an unprivileged user (appuser) limits what they can touch.
# =============================================================================

RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

# =============================================================================
# 4. Leverage Docker Layer Caching for Dependencies
# -----------------------------------------------------------------------------
# We copy requirements.txt and install packages BEFORE copying worker.py.
# Why? Docker caches each layer. When you edit worker.py, Docker reuses the
# cached pip install layer instead of re-downloading boto3 every single build!
# =============================================================================

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy only the worker application code (and assign ownership to appuser)
COPY --chown=appuser:appgroup src/worker/worker.py ./worker.py

# Switch from root to the unprivileged user before starting the app
USER appuser

# Run the SQS consumer worker
CMD ["python", "worker.py"]
