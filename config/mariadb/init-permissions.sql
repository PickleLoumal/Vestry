-- MariaDB Initialization Script for Vestry
-- Grants external connection permissions for Docker network access

-- Grant permissions from any host in Docker network (172.x.x.x)
-- This allows vestry_brain container and local development to connect
GRANT ALL PRIVILEGES ON firefly.* TO 'firefly'@'%' IDENTIFIED BY '12b9c92323d1b6deb79c2c723309c70e';

-- Grant specific permissions for common Docker network ranges
GRANT ALL PRIVILEGES ON firefly.* TO 'firefly'@'172.%' IDENTIFIED BY '12b9c92323d1b6deb79c2c723309c70e';

-- Ensure localhost still works
GRANT ALL PRIVILEGES ON firefly.* TO 'firefly'@'localhost' IDENTIFIED BY '12b9c92323d1b6deb79c2c723309c70e';

-- Apply changes immediately
FLUSH PRIVILEGES;

