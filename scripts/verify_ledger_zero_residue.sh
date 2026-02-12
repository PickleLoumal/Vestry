#!/usr/bin/env bash
# Verification Gates for Self-Hosted Ledger Hard Cut
# Enforces zero Firefly/Beancount/MariaDB residue per plan.
# Run from project root: ./scripts/verify_ledger_zero_residue.sh

set -e

echo "=== Ledger Zero-Residue Verification ==="

# Gate A: Backend runtime code
echo -n "Gate A (Backend residue): "
if rg -q "Firefly|firefly|Beancount|beancount|aiomysql|mariadb" vestry/ 2>/dev/null; then
  echo "FAIL - Found residue in vestry/"
  rg "Firefly|firefly|Beancount|beancount|aiomysql|mariadb" vestry/ || true
  exit 1
fi
echo "PASS"

# Gate B: Frontend residue (no /beancount/*, no useBeancount*)
echo -n "Gate B (Frontend residue): "
if grep -rE "useBeancount|/beancount/" frontend/src 2>/dev/null | grep -v ChangelogPage | grep -v "\.d\.ts" | grep -q .; then
  echo "FAIL - Found Beancount exports/paths in frontend"
  grep -rnE "useBeancount|/beancount/" frontend/src || true
  exit 1
fi
echo "PASS"

# Gate C: Dependency manifests (no beancount, aiomysql, mcp, fastmcp, langgraph-bigtool)
echo -n "Gate C (Dependency residue): "
for pkg in beancount aiomysql "langgraph-bigtool" mcp fastmcp; do
  if grep -qE "${pkg}" pyproject.toml requirements.txt 2>/dev/null; then
    echo "FAIL - Found ${pkg} in dependency manifests"
    grep -n "${pkg}" pyproject.toml requirements.txt 2>/dev/null || true
    exit 1
  fi
done
echo "PASS"

# Gate D: Infrastructure
echo -n "Gate D (Infra residue): "
if grep -qE "mariadb|firefly|Firefly" docker-compose.yml start.sh 2>/dev/null; then
  echo "FAIL - Found MariaDB/Firefly in docker-compose or start.sh"
  grep -nE "mariadb|firefly|Firefly" docker-compose.yml start.sh 2>/dev/null || true
  exit 1
fi
if [ -f Dockerfile.ledger ] || [ -f config/firefly-headless.env ]; then
  echo "FAIL - Legacy files still exist (Dockerfile.ledger, config/firefly-headless.env)"
  exit 1
fi
echo "PASS"

echo ""
echo "All gates PASSED. Zero residue verified."
