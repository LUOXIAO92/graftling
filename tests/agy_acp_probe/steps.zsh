#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Minimal probes of a REAL `agy acp` (ACP stdio JSON-RPC): the protocol facts the antigravity child Runtime and
# tests/agy_acp_standin.py are built on. Each prompt step uses the cheapest model it can name and tiny prompts.
# Only the unmodified `agy acp` is started; no credential or login file is read, printed or copied (login is judged
# only by whether session/new succeeds); no ANTIGRAVITY_* variable reaches any started process. Every started process
# gets an ALLOWLIST environment (HOME USER PATH TERM TMPDIR LANG); probe.py stops if a credential- or provider-like
# name is in it (names only). agy runs with its cwd in a marked scratch project under ${TMPDIR:-/tmp}/agy-acp-probe
# with no AGENTS.md/.agents/GEMINI.md/.git/.graphtraj/.claude in it or any ancestor.
#
# Run one step at a time:  zsh <this file> <STEP> <evidence directory>
# order: preflight -> caps -> mcp -> permission -> cancel -> resume -> cleanup
# Every step except cleanup needs network access and agy's own login and data directory (~/.gemini/antigravity-cli,
# which agy writes): run it outside any sandbox that withholds them.
#   preflight  Quota: none (no prompt). <1 min. Locates agy; `agy --version`, `agy acp --help`, `agy --help`;
#              initialize + session/new; prints the models and whether agy is logged in.
#   caps       Quota: none. <1 min. agentCapabilities; session/new models/modes/configOptions; one real model switch
#              (session/set_model, else session/set_config_option); session/list when advertised.
#   mcp        Quota: 1 tiny prompt. 1-3 min. session/new with a stdio MCP server whose env carries
#              GRAFTLING_CONNECTION: whether it arrives, the server's ancestry relative to agy, the tool call,
#              update kinds, usage and model fields.
#   permission Quota: 1 tiny prompt (2 if --sandbox exists). 1-4 min. session/request_permission shapes (answered
#              allow_once by the probe), with and without --sandbox.
#   cancel     Quota: 3 tiny prompts. 1-4 min. Cancel while streaming, and with a permission request pending (then
#              answered "cancelled"); stopReason, timing, cleanup, and a next prompt in the same Session.
#   resume     After mcp. Quota: 1 tiny prompt. 1-3 min. session/load of the mcp step's Session in a new process,
#              replayed updates, a continuity check; locates <agy data>/brain/<sessionId>/.system_generated/logs/
#              transcript_full.jsonl for the probes' own Sessions only, copies it and summarizes its usage fields.
#   cleanup    Network: none. <5 s. Removes only the scratch root carrying this script's mark.
# Evidence (raw JSON-RPC both ways, agy stderr, facts.json): <evidence directory>/<step>/. A re-run of a step renames
# that step's earlier evidence. It holds Session ids and local paths: keep it out of public repositories.
# Variables: AGY_PROBE_AGY (the agy to probe; default `agy` on PATH, ~/.local/bin, /opt/homebrew/bin, /usr/local/bin),
# AGY_PROBE_PYTHON (a Python >= 3.9 for probe.py and its MCP server; default python3 on PATH), AGY_PROBE_SCRATCH.
emulate -L zsh
setopt pipe_fail no_unset extended_glob
THIS=${0:A}
SD=${0:A:h}
STEP=${1:-}
EVIDENCE=${2:-}
SCRATCH=${AGY_PROBE_SCRATCH:-${TMPDIR:-/tmp}/agy-acp-probe}
SCRATCH=${SCRATCH%/}
MARK=.made-by-agy-acp-probe
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)

usage() { print -r -- "usage: zsh $THIS preflight|caps|mcp|permission|cancel|resume|cleanup <evidence directory>"; }
next() { print -- "\n==> next: $*"; }
verdict() { print -- "\nVERDICT $STEP: $*"; }
clean_run() { /usr/bin/env -i HOME=$HOME USER=${USER:-} PATH=$PATH TERM=${TERM:-dumb} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-C} "$@"; }

if [[ -z $STEP || -z $EVIDENCE ]]; then
  usage
  exit 64
fi
EVIDENCE=${EVIDENCE:A}
PY=${AGY_PROBE_PYTHON:-$(whence -p python3 || true)}
AGY=${AGY_PROBE_AGY:-$(whence -p agy || true)}
if [[ -z $AGY || -z $PY ]]; then
  verdict "BLOCKED: agy (${AGY:-not found}) or python3 (${PY:-not found}) is missing."
  next "zsh $THIS preflight $EVIDENCE   # after installing or naming it"
  exit 1
fi
if [[ -e $SCRATCH && ! -e $SCRATCH/$MARK ]]; then
  verdict "STOP: $SCRATCH exists without $MARK; move it aside."
  exit 1
fi
mkdir -p $SCRATCH $EVIDENCE && touch $SCRATCH/$MARK

probe() {
  local step=$1 after=$2
  if [[ -e $EVIDENCE/$step ]]; then
    local aside=$EVIDENCE/$step.before-$(date +%Y%m%dT%H%M%S)
    mv $EVIDENCE/$step $aside && print -r -- "evidence of an earlier run kept as $aside"
  fi
  mkdir -p $EVIDENCE/$step
  print -r -- "### $step: agy=$AGY evidence=$EVIDENCE/$step scratch=$SCRATCH"
  clean_run $PY -I $SD/probe.py $step $AGY $EVIDENCE $SCRATCH $SD 2>&1 | tee $EVIDENCE/$step/console.txt
  local code=$?
  if (( code == 0 )); then
    verdict "FACTS RECORDED (raw transcripts and facts.json in $EVIDENCE/$step)."
  else
    verdict "INCOMPLETE (exit $code): the FACT lines above and $EVIDENCE/$step show what was observed."
  fi
  next "$after"
  return $code
}

case $STEP in
  preflight)
    print -r -- "agy: $AGY"
    print -r -- "agy --version: $(clean_run $AGY --version 2>&1 </dev/null)"
    print -r -- "--- agy acp --help"; clean_run $AGY acp --help 2>&1 </dev/null
    print -r -- "--- agy --help";     clean_run $AGY --help 2>&1 </dev/null
    probe preflight "zsh $THIS caps $EVIDENCE" ;;
  caps)       probe caps "zsh $THIS mcp $EVIDENCE" ;;
  mcp)        probe mcp "zsh $THIS permission $EVIDENCE" ;;
  permission) probe permission "zsh $THIS cancel $EVIDENCE" ;;
  cancel)     probe cancel "zsh $THIS resume $EVIDENCE" ;;
  resume)
    [[ -f $EVIDENCE/mcp/session.json ]] || { verdict "BLOCKED: run the mcp step first."; next "zsh $THIS mcp $EVIDENCE"; exit 1; }
    probe resume "zsh $THIS cleanup $EVIDENCE" ;;
  cleanup)
    rm -rf -- $SCRATCH
    verdict "removed $SCRATCH (evidence kept in $EVIDENCE)."
    next "(none)" ;;
  *)
    usage
    exit 64 ;;
esac
