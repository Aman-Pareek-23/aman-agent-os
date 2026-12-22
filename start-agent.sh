#!/bin/zsh
# Universal Local Mac + Chrome + Video + Job Agent Launcher
# Usage:
#   ./start-agent.sh                     # auto-picks qwen3.5:9b-32k if installed, else qwen3.5:4b-32k
#   ./start-agent.sh qwen3.5:4b-32k      # fast lightweight 5GB MLX model

set -euo pipefail

export PATH="$HOME/.local/bin:$HOME/.local/node/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Ollama is not reachable at http://127.0.0.1:11434. Please start the Ollama app first."
  exit 1
fi

DEFAULT_MODEL="qwen3.5:9b-32k"
if [[ "${1:-}" == "--coder" ]]; then
  shift
  if ollama list 2>/dev/null | awk '{print $1}' | grep -qx "qwen3.6:27b-coding-16k"; then
    DEFAULT_MODEL="qwen3.6:27b-coding-16k"
  elif ollama list 2>/dev/null | awk '{print $1}' | grep -qx "qwen3.6:27b-coding"; then
    DEFAULT_MODEL="qwen3.6:27b-coding"
  fi
elif [[ "${1:-}" == "--fast" ]]; then
  shift
fi

MODEL="${1:-$DEFAULT_MODEL}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

cd "$SCRIPT_DIR"
echo "Starting Universal Local Agent (Claude Code + Ollama MLX)"
echo "Model:     $MODEL"
echo "Workspace: $SCRIPT_DIR"
echo "MCPs:      playwright (real Chrome), ddg-search, markitdown, macos-automator, local-memory, smart-job-apply-mcp"

export ANTHROPIC_BASE_URL="http://127.0.0.1:11434"
export ANTHROPIC_AUTH_TOKEN="ollama"
export ANTHROPIC_API_KEY="ollama"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="$MODEL"
export ANTHROPIC_DEFAULT_SONNET_MODEL="$MODEL"
export ANTHROPIC_DEFAULT_OPUS_MODEL="$MODEL"
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
export CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING=1
export MAX_THINKING_TOKENS=0
export CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192
export CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=15

exec claude \
  --model "$MODEL" \
  --dangerously-skip-permissions \
  --permission-mode bypassPermissions \
  --effort low \
  --disallowedTools "WebSearch,WebFetch,Agent,Task" \
  "${@:2}"
