#!/bin/bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE_ROOT="$(cd "${REPO_ROOT}/.." && pwd)"
BUILD_DIR="${REPO_ROOT}/build/lambda"
DIST_DIR="${REPO_ROOT}/dist"
TMP_REQ="${BUILD_DIR}/requirements.runtime.txt"
CONSTRAINTS_FILE="${BUILD_DIR}/constraints.txt"
DOCKER_IMAGE="${DOCKER_IMAGE:-public.ecr.aws/sam/build-python3.11:latest-arm64}"

if [[ -z "${PIP_INDEX_URL:-}" && -z "${PIP_EXTRA_INDEX_URL:-}" ]]; then
  echo "Set PIP_INDEX_URL or PIP_EXTRA_INDEX_URL to the AWS CodeArtifact Python index URL." >&2
  exit 1
fi

PIP_ENV_ARGS=()
if [[ -n "${PIP_INDEX_URL:-}" ]]; then
  PIP_ENV_ARGS+=("-e" "PIP_INDEX_URL")
fi
if [[ -n "${PIP_EXTRA_INDEX_URL:-}" ]]; then
  PIP_ENV_ARGS+=("-e" "PIP_EXTRA_INDEX_URL")
fi

rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}" "${DIST_DIR}"
rm -f "${DIST_DIR}/business-service-lambda.zip"

grep -Ev '^\s*($|#|-e ../ominsights-shared|pytest|pytest-asyncio|pytest-cov|black|ruff)' \
  "${REPO_ROOT}/requirements.txt" > "${TMP_REQ}"

cat > "${CONSTRAINTS_FILE}" <<'EOF'
PyMuPDF==1.27.2.3
numpy==2.4.4
EOF

docker run --rm --platform linux/arm64 \
  -u "$(id -u):$(id -g)" \
  -e HOME=/tmp \
  -e PIP_DISABLE_PIP_VERSION_CHECK=1 \
  "${PIP_ENV_ARGS[@]}" \
  -v "${WORKSPACE_ROOT}:/workspace" \
  -w /workspace/om-insights-business-service \
  "${DOCKER_IMAGE}" \
  /bin/bash -lc "
    python -m pip install --quiet --only-binary=:all: \
      --constraint /workspace/om-insights-business-service/build/lambda/constraints.txt \
      --target /workspace/om-insights-business-service/build/lambda \
      -r /workspace/om-insights-business-service/build/lambda/requirements.runtime.txt &&
    PYTHONPATH=/workspace/om-insights-business-service/build/lambda \
      python -c 'from shared_layer.package_info import package_summary; print(package_summary())'
  "

for path in adapters api config models repositories security services; do
  cp -R "${REPO_ROOT}/${path}" "${BUILD_DIR}/"
done

for file in app.py handler.py container.py exceptions.py metadata.yaml; do
  cp "${REPO_ROOT}/${file}" "${BUILD_DIR}/"
done

find "${BUILD_DIR}" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "${BUILD_DIR}" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete

(cd "${BUILD_DIR}" && zip -qr "${DIST_DIR}/business-service-lambda.zip" .)
