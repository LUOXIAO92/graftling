#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Minimal REAL `agy acp` protocol probes for graftling's antigravity child Runtime (ACP stdio JSON-RPC).
# The user authorized these probes (cheapest model, tiny prompts). They calibrate tests/agy_acp_standin.py.
# RED LINES: only the unmodified official `agy acp` is started; no credential/OAuth file is read, printed or copied
# (login is judged only by whether session/new succeeds); no ANTIGRAVITY_* variable reaches any started process.
# Every started process gets an ALLOWLIST environment (HOME USER PATH TERM TMPDIR LANG); probe.py STOPs if a
# credential- or provider-like name is in it (names only). agy runs with its cwd in a marked scratch project under
# ${TMPDIR:-/tmp}/agy-acp-probe-678 with no AGENTS.md/.agents/GEMINI.md/.git/.graphtraj/.claude in it or any ancestor.
# Run one step at a time:  zsh <this file> <STEP>
# order: preflight -> caps -> mcp -> permission -> cancel -> resume -> cleanup
#   preflight  Who: Main. Dialog: Main's approval to run outside its sandbox (agy needs network and its own login);
#              choose allow (this command only). Login: none asked (the user's existing agy login is used as is).
#              Network: Antigravity (session/new lists models). Quota: none (no prompt). <1 min. Locates agy,
#              `agy --version`, `agy acp --help`, `agy --help`; initialize + session/new; prints models and login.
#   caps       Who: Main. Dialog: as preflight. Network: Antigravity. Quota: none (no prompt). <1 min. Spec item 1 and
#              3: agentCapabilities, session/new models/modes/configOptions shapes, one real model switch (set_model,
#              else set_config_option), session/list if advertised.
#   mcp        Who: Main. Dialog: as preflight. Network: Antigravity. Quota: 1 tiny prompt. 1-3 min. Spec item 2 (and
#              6): session/new with a stdio MCP server whose env carries GRAFTLING_CONNECTION; whether it arrives, the
#              server's ancestry relative to the agy process, the tool call; update kinds; usage/model fields.
#   permission Who: Main. Dialog: as preflight. Network: Antigravity. Quota: 1 tiny prompt (2 if --sandbox exists).
#              1-4 min. Spec item 4: session/request_permission request/response shapes (answered allow_once by the
#              probe), with and without --sandbox.
#   cancel     Who: Main. Dialog: as preflight. Network: Antigravity. Quota: 3 tiny prompts. 1-4 min. Spec item 5:
#              cancel while streaming, and cancel with a permission request pending (then answered "cancelled");
#              stopReason, timing, cleanup, and a next prompt in the same session.
#   resume     Who: Main, after mcp. Dialog: as preflight. Network: Antigravity. Quota: 1 tiny prompt. 1-3 min. Spec
#              item 6 and resume: session/load of the mcp step's session in a fresh process, replayed updates, a
#              continuity check; locates <appDataDir>/brain/<sessionId>/.system_generated/logs/transcript_full.jsonl
#              for the probes' sessions only, copies it to the evidence and summarizes its usage/model fields.
#   cleanup    Who: Main. Dialog: none. Network: none. <5 s. Removes only the scratch root carrying this script's mark.
# Evidence (raw JSON-RPC both ways, agy stderr, facts.json): EVIDENCE below, one directory per step.
# Rehearsal knobs (Engineer only; Main leaves them unset): V678_AGY (a stand-in agy), V678_EVIDENCE, V678_SCRATCH.
emulate -L zsh
setopt pipe_fail no_unset extended_glob
THIS=${0:A}
SD=${0:A:h}
CLONE=${SD:h:h}                                   # the graftling checkout: <...>/.scratch/678/graftling
EVIDENCE=${V678_EVIDENCE:-${CLONE:h}/probe-evidence}
SCRATCH=${V678_SCRATCH:-${TMPDIR:-/tmp}/agy-acp-probe-678}
SCRATCH=${SCRATCH%/}
MARK=.made-by-agy-acp-probe-678
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
PY=/usr/bin/python3

next() { print -- "\n==> next (paste as is): $*"; }
verdict() { print -- "\nVERDICT $STEP: $*"; }
clean_run() { /usr/bin/env -i HOME=$HOME USER=${USER:-} PATH=$PATH TERM=${TERM:-dumb} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-C} "$@"; }

AGY=${V678_AGY:-$(whence -p agy || true)}
if [[ -z $AGY ]]; then
  verdict "BLOCKED: agy is not on PATH (also looked in ~/.local/bin, /opt/homebrew/bin, /usr/local/bin)."
  next "zsh $THIS preflight   # after installing/locating agy"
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
    verdict "FACTS RECORDED (raw transcripts and facts.json in $EVIDENCE/$step). Relay this output to the Engineer."
  else
    verdict "INCOMPLETE (exit $code): the FACT lines above and $EVIDENCE/$step show what was observed. Relay as is."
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
    probe preflight "zsh $THIS caps" ;;
  caps)       probe caps "zsh $THIS mcp" ;;
  mcp)        probe mcp "zsh $THIS permission" ;;
  permission) probe permission "zsh $THIS cancel" ;;
  cancel)     probe cancel "zsh $THIS resume" ;;
  resume)
    [[ -f $EVIDENCE/mcp/session.json ]] || { verdict "BLOCKED: run the mcp step first."; next "zsh $THIS mcp"; exit 1; }
    probe resume "zsh $THIS cleanup" ;;
  cleanup)
    rm -rf -- $SCRATCH
    verdict "removed $SCRATCH (evidence kept in $EVIDENCE)."
    next "(none: relay all step outputs and $EVIDENCE to the Engineer)" ;;
  *)
    print -r -- "usage: zsh $THIS preflight|caps|mcp|permission|cancel|resume|cleanup"
    exit 64 ;;
esac
