---
name: macos-cleanup
description: Clean macOS system caches, Docker, development tools (Cursor/VSCode), and analyze disk usage. Use when the user mentions disk space, cache cleanup, storage full, or wants to free up space on Mac.
---

# macOS System Cleanup

## Quick Reference

| Target | Command | Typical Savings |
|--------|---------|-----------------|
| Docker overview | `docker system df` | - |
| Docker prune | `docker system prune -a -f && docker builder prune -a -f` | 5-15GB |
| Cursor cache | See below | 2-5GB |
| VSCode cache | See below | 500MB-2GB |
| uv cache | `uv cache dir` then clean | 1-5GB |

## Docker Cleanup

### Check usage
```bash
docker system df
```

### Safe cleanup (keeps running containers)
```bash
docker system prune -a -f && docker builder prune -a -f
```

### Verify running containers first
```bash
docker ps --format "table {{.ID}}\t{{.Image}}\t{{.Names}}\t{{.Status}}"
```

## Cursor Cache Cleanup

### Check size
```bash
du -sh ~/Library/"Application Support"/Cursor
```

### Safe to delete (will auto-rebuild)
```bash
# State backup (often 2-3GB)
rm -f ~/Library/"Application Support"/Cursor/User/globalStorage/state.vscdb.backup

# Caches
rm -rf ~/Library/"Application Support"/Cursor/CachedData
rm -rf ~/Library/"Application Support"/Cursor/CachedExtensionVSIXs
rm -rf ~/Library/"Application Support"/Cursor/logs
rm -rf ~/Library/"Application Support"/Cursor/User/History
```

## VSCode Cache Cleanup

```bash
rm -rf ~/Library/"Application Support"/Code/CachedData
rm -rf ~/Library/"Application Support"/Code/CachedExtensionVSIXs
rm -rf ~/Library/"Application Support"/Code/Cache
rm -rf ~/Library/"Application Support"/Code/User/History
rm -rf ~/Library/"Application Support"/Code/logs
```

## Library Folder Analysis

### Top space consumers
```bash
# Application Support
du -sh ~/Library/"Application Support"/* 2>/dev/null | sort -hr | head -20

# Containers (sandboxed apps)
du -sh ~/Library/Containers/* 2>/dev/null | sort -hr | head -15

# Group Containers
du -sh ~/Library/"Group Containers"/* 2>/dev/null | sort -hr | head -15

# Caches
du -sh ~/Library/Caches/* 2>/dev/null | sort -hr | head -15
```

### Common large items

| Path | What it is | Safe to delete? |
|------|------------|-----------------|
| `Containers/com.docker.docker` | Docker VM disk | ❌ No |
| `Containers/com.tencent.xinWeChat` | WeChat data | ⚠️ Clean in app |
| `Group Containers/*.HAServer` | Home Assistant VM | ❌ If using |
| `Application Support/Cursor` | Cursor IDE | ✅ Caches only |
| `Application Support/Google` | Chrome profile | ⚠️ Careful |
| `Caches/*` | App caches | ✅ Generally safe |

### System processes explained

| Process | Purpose |
|---------|---------|
| `mediaanalysisd` | Photo analysis (faces, objects) |
| `wallpaper.agent` | Dynamic wallpaper cache |
| `geod` | Maps/location cache |
| `photoanalysisd` | Photos app ML features |

## uv Cache Management

### Check location
```bash
uv cache dir
```

### Clean cache
```bash
uv cache clean
```

### Set custom cache location (add to shell profile)
```bash
export UV_CACHE_DIR="/path/to/external/drive/.uv-cache"
```

## Cleanup Workflow

1. **Check Docker** → `docker system df`
2. **Prune Docker** → `docker system prune -a -f`
3. **Check Cursor** → `du -sh ~/Library/"Application Support"/Cursor`
4. **Clean Cursor caches** → Delete safe items
5. **Scan Library** → Identify large folders
6. **Clean app-specific** → WeChat in-app, etc.

## Safety Notes

- ❌ Never delete `*.vscdb` (only `.backup`)
- ❌ Never delete running Docker containers
- ❌ Never delete `com.apple.*` containers blindly
- ⚠️ Containers folder items need app uninstall to fully remove
- ✅ `Caches/` folder items are generally safe
