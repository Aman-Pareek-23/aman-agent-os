#!/bin/zsh
# Launch Claude Code in this workspace backed by a local Ollama model.
# Usage:
#   ./start-claude-local.sh                     # defaults to qwen3.5:4b-32k (100% GPU MLX, 32k ctx)
#   ./start-claude-local.sh qwen3.5:9b          # stronger 9B MLX model (after `ollama pull qwen3.5:9b`)
#   ./start-claude-local.sh qwen3-coder:latest  # 30B MoE (heavier on 24 GB RAM)

set -euo pipefail

export PATH="$HOME/.local/bin:$HOME/.local/node/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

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

if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Ollama is not reachable at http://127.0.0.1:11434. Please open the Ollama app or run 'ollama serve' first."
  exit 1
fi

cd "$SCRIPT_DIR"
# Ensure shared Chrome profile has CDP :9222 active so fast shell commands (`./job_engine.py auto-apply`) work in ~5s
./job_engine.py ensure-chrome >/dev/null 2>&1 || true

echo "Starting Claude Code with local Ollama model: $MODEL"
echo "Workspace: $SCRIPT_DIR (MCP servers loaded from .mcp.json)"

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

# Note:
# - --dangerously-skip-permissions + --permission-mode bypassPermissions +
#   .claude/settings.json disableAutoMode="disable" COMPLETELY kill Claude Code's
#   background "auto mode" classifier LLM call (which otherwise wipes Ollama's
#   32k KV cache on every tool call and causes 4-30 minute stalls!).
#   Safety is enforced deterministically in <10ms by hooks/circuit_breaker.py.
# - --disallowedTools disables WebSearch & WebFetch (Anthropic cloud-only;
#   fail on local Ollama and trigger infinite retry loops) and Agent/Task subagents.
exec claude \
  --model "$MODEL" \
  --dangerously-skip-permissions \
  --permission-mode bypassPermissions \
  --effort low \
  --disallowedTools "WebSearch,WebFetch,Agent,Task" \
  "${@:2}"
