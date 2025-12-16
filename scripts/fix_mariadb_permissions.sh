#!/bin/bash
# Fix MariaDB external connection permissions for existing databases
# Run this if you get "Access denied for user 'firefly'@'172.x.x.x'" errors

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "🔧 Fixing MariaDB permissions for Vestry..."

# Check if container is running
if ! docker ps --format '{{.Names}}' | grep -q "vestry-ledger-db"; then
    echo "❌ vestry-ledger-db container is not running. Start it first with: docker compose up -d ledger_db"
    exit 1
fi

# Get root password from container logs (MYSQL_RANDOM_ROOT_PASSWORD generates one)
echo "📋 Looking for root password in container logs..."
ROOT_PASSWORD=$(docker logs vestry-ledger-db 2>&1 | grep "GENERATED ROOT PASSWORD" | awk '{print $NF}')

if [ -z "$ROOT_PASSWORD" ]; then
    echo "⚠️  Could not find auto-generated root password in logs."
    echo "   This may happen if the container has been running for a while."
    echo ""
    echo "Manual fix options:"
    echo "1. Recreate the database volume (WARNING: data loss):"
    echo "   docker compose down -v && docker compose up -d ledger_db"
    echo ""
    echo "2. Or manually grant permissions by exec into container:"
    echo "   docker exec -it vestry-ledger-db mysql -u firefly -p"
    echo "   (password: 12b9c92323d1b6deb79c2c723309c70e)"
    echo "   Then run:"
    echo "   GRANT ALL PRIVILEGES ON firefly.* TO 'firefly'@'%' IDENTIFIED BY '12b9c92323d1b6deb79c2c723309c70e';"
    echo "   FLUSH PRIVILEGES;"
    exit 1
fi

echo "✅ Found root password, applying permissions..."

# Execute the SQL script
docker exec -i vestry-ledger-db mysql -u root -p"$ROOT_PASSWORD" < "$PROJECT_ROOT/config/mariadb/init-permissions.sql"

echo "✅ MariaDB permissions fixed successfully!"
echo ""
echo "Test connection with:"
echo "  docker exec -it vestry-ledger-db mysql -u firefly -p12b9c92323d1b6deb79c2c723309c70e -e 'SELECT 1'"

