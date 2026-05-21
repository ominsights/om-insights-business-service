#!/bin/bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE_ROOT="$(cd "${REPO_ROOT}/.." && pwd)"
BUILD_DIR="${REPO_ROOT}/build/lambda"
DIST_DIR="${REPO_ROOT}/dist"
TMP_REQ="${BUILD_DIR}/requirements.runtime.txt"
DOCKER_IMAGE="${DOCKER_IMAGE:-public.ecr.aws/sam/build-python3.11:latest-arm64}"

# This script builds the production Lambda artifact from runtime-only
# dependencies plus first-party source directories. Keep the directory copy list
# aligned with the Lambda handler paths in infra/stacks/business_service_stack.py;
# missing a bootstrap or handler folder can pass local tests but fail only after
# deploy.
resolve_pip_index_from_config() {
  python3 -m pip config get global.index-url 2>/dev/null || true
}

if [[ -z "${PIP_INDEX_URL:-}" && -z "${PIP_EXTRA_INDEX_URL:-}" ]]; then
  PIP_INDEX_URL="$(resolve_pip_index_from_config)"
  if [[ -n "${PIP_INDEX_URL}" ]]; then
    export PIP_INDEX_URL
  fi
fi

if [[ -z "${PIP_INDEX_URL:-}" && -z "${PIP_EXTRA_INDEX_URL:-}" ]]; then
  cat >&2 <<'EOF'
Missing CodeArtifact pip index.

Run:
  make setup-codeartifact

or export PIP_INDEX_URL / PIP_EXTRA_INDEX_URL before make build.
EOF
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker CLI is required for make build but was not found on PATH." >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  cat >&2 <<'EOF'
Docker is installed but the daemon is not reachable.

Start Docker Desktop or your Docker daemon, then rerun:
  make build
EOF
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

grep -Ev '^\s*($|#|-e ../ominsights-shared)' \
  "${REPO_ROOT}/requirements.txt" > "${TMP_REQ}"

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
      --target /workspace/om-insights-business-service/build/lambda \
      -r /workspace/om-insights-business-service/build/lambda/requirements.runtime.txt &&
    PYTHONPATH=/workspace/om-insights-business-service/build/lambda \
      python -c 'from shared_layer.package_info import package_summary; print(package_summary())'
  "

for path in adapters api app_bootstrap config lambda_handlers models repositories security services; do
  cp -R "${REPO_ROOT}/${path}" "${BUILD_DIR}/"
done

for file in app.py container.py exceptions.py metadata.yaml; do
  cp "${REPO_ROOT}/${file}" "${BUILD_DIR}/"
done

find "${BUILD_DIR}" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "${BUILD_DIR}" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete

(cd "${BUILD_DIR}" && zip -qr "${DIST_DIR}/business-service-lambda.zip" .)
