#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"

choose_python() {
  if [[ -n "${PYTHON_BOOTSTRAP:-}" && -x "${PYTHON_BOOTSTRAP}" ]]; then
    echo "${PYTHON_BOOTSTRAP}"
    return 0
  fi

  for candidate in python3.12 python3.11; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      echo "${candidate}"
      return 0
    fi
  done

  if command -v uv >/dev/null 2>&1; then
    uv python install 3.11 >/dev/null
    uv venv --python 3.11 "${VENV_DIR}" >/dev/null
    echo "${VENV_DIR}/bin/python"
    return 0
  fi

  local sibling_ce_python="${ROOT_DIR}/../om-insights-context-engine/.venv/bin/python"
  if [[ -x "${sibling_ce_python}" ]]; then
    echo "${sibling_ce_python}"
    return 0
  fi

  echo "No Python 3.11+ interpreter found. Install python3.11 or uv, or set PYTHON_BOOTSTRAP=/path/to/python3.11." >&2
  return 1
}

if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
  PYTHON_BIN="$(choose_python)"
  if [[ "${PYTHON_BIN}" != "${VENV_DIR}/bin/python" ]]; then
    "${PYTHON_BIN}" -m venv "${VENV_DIR}"
  fi
fi

"${VENV_DIR}/bin/python" -m pip install --upgrade pip
"${VENV_DIR}/bin/python" -m pip install -r "${ROOT_DIR}/requirements-dev.txt"

echo "Bootstrap complete: ${VENV_DIR}/bin/python"
