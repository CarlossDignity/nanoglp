#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="${REPO_ROOT}/.agents/plugins/superpowers"
SUPERPOWERS_REPO="https://github.com/obra/superpowers.git"
SUPERPOWERS_TAG="v7.0.2"

if [ -f "${TARGET_DIR}/.antigravity-plugin/plugin.json" ]; then
  SKILL_COUNT="$(find "${TARGET_DIR}/skills" -maxdepth 2 -name SKILL.md | wc -l | tr -d ' ')"
  echo "Superpowers already installed at ${TARGET_DIR} (${SKILL_COUNT} skills)."
  exit 0
fi

mkdir -p "${REPO_ROOT}/.agents/plugins"
echo "Installing Superpowers (${SUPERPOWERS_TAG}) into ${TARGET_DIR}..."
git clone --depth 1 --branch "${SUPERPOWERS_TAG}" "${SUPERPOWERS_REPO}" "${TARGET_DIR}"

if [ ! -f "${TARGET_DIR}/.antigravity-plugin/plugin.json" ]; then
  echo "ERROR: Superpowers plugin manifest not found after clone." >&2
  exit 1
fi

SKILL_COUNT="$(find "${TARGET_DIR}/skills" -maxdepth 2 -name SKILL.md | wc -l | tr -d ' ')"
echo "Superpowers ${SUPERPOWERS_TAG} installed successfully (${SKILL_COUNT} skills verified)."
