#!/usr/bin/env bash
# Secret scan of tracked + staged files. Uses gitleaks when installed; otherwise a
# conservative grep for common credential patterns. Exit 1 on any finding.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

if command -v gitleaks >/dev/null 2>&1; then
  gitleaks detect --no-banner --redact --source .
  exit $?
fi

echo "gitleaks not installed - running pattern scan"
patterns=(
  'AKIA[0-9A-Z]{16}'                                 # AWS access key id
  'gh[pousr]_[A-Za-z0-9]{36,}'                       # GitHub tokens
  'sk-[A-Za-z0-9_-]{20,}'                            # OpenAI/Anthropic-style keys
  'xox[baprs]-[A-Za-z0-9-]{10,}'                     # Slack tokens
  '-----BEGIN (RSA|EC|OPENSSH|DSA|PGP) PRIVATE KEY'  # private keys
  '(api|secret|access)[_-]?key[[:space:]]*[:=][[:space:]]*["'"'"'][A-Za-z0-9/+_-]{16,}'
  'password[[:space:]]*[:=][[:space:]]*["'"'"'][^"'"'"'$]{6,}'
)
files=$(git ls-files --cached --others --exclude-standard | grep -v -E '^scripts/secret_scan\.sh$' || true)
found=0
for p in "${patterns[@]}"; do
  if [ -n "$files" ] && echo "$files" | xargs grep -nIE -- "$p" 2>/dev/null; then
    found=1
  fi
done
for f in .env id_rsa id_ed25519 credentials.json; do
  if echo "$files" | grep -qx "$f"; then echo "tracked sensitive file: $f"; found=1; fi
done
if [ "$found" -ne 0 ]; then echo "SECRET SCAN: FINDINGS ABOVE"; exit 1; fi
echo "SECRET SCAN: clean ($(echo "$files" | wc -l | tr -d ' ') files checked)"
