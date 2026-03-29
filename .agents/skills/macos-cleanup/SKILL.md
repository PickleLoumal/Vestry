---
name: macos-cleanup
description: Clean macOS system caches, Docker, development tools (Cursor/VSCode), and analyze disk usage. Use when the user mentions disk space, cache cleanup, storage full, or wants to free up space on Mac.
---

# macOS System Cleanup

## Quick Reference

| Target | Command | Typical Savings |
|--------|---------|-----------------|
| Docker overview | `docker system df` | - |
| Docker images only (unused) | `docker image prune -a -f` | varies |
| Docker full prune + build cache | `docker system prune -a -f && docker builder prune -a -f` | 5-15GB |
| Cursor cache | See below | 2-5GB |
| VSCode cache | See below | 500MB-2GB |
| `~/Library/Caches` | See below (exclude WeChat; expect some EP perm failures) | 1-5GB+ |
| uv cache | `uv cache dir` then `uv cache clean` | 1-5GB |

## Docker Cleanup

### Check usage
```bash
docker system df
```

### Verify containers first
```bash
docker ps -a --format "table {{.Names}}\t{{.Image}}\t{{.Status}}"
```

### Unused images only (keeps all images referenced by any container, running or stopped)
```bash
docker image prune -a -f
```
- Frees layers for images **not** used by any container. Removed images must be **pulled or built again** if needed.
- To also drop a stopped container’s image: `docker rm <container>` then prune again.

### Full cleanup (unused containers, networks, images + builder cache)
```bash
docker system prune -a -f && docker builder prune -a -f
```
- Broader than images-only. Confirm no dependency on “dormant” containers before `-a`.

## Cursor Cache Cleanup

### Check size
```bash
du -sh ~/Library/"Application Support"/Cursor
```

### Break down large folders (read-only)
```bash
du -sh ~/Library/"Application Support"/Cursor/* 2>/dev/null | sort -hr | head -15
du -sh ~/Library/"Application Support"/Cursor/User/globalStorage/* 2>/dev/null | sort -hr | head -10
```

### Safe to delete (will auto-rebuild) — **quit Cursor first**
```bash
# State backup only (never delete state.vscdb itself)
rm -f ~/Library/"Application Support"/Cursor/User/globalStorage/state.vscdb.backup

# Caches
rm -rf ~/Library/"Application Support"/Cursor/CachedData
rm -rf ~/Library/"Application Support"/Cursor/CachedExtensionVSIXs
rm -rf ~/Library/"Application Support"/Cursor/Cache
rm -rf ~/Library/"Application Support"/Cursor/logs
rm -rf ~/Library/"Application Support"/Cursor/User/History
```

## VSCode Cache Cleanup

**Quit VS Code first**, then:
```bash
rm -rf ~/Library/"Application Support"/Code/CachedData
rm -rf ~/Library/"Application Support"/Code/CachedExtensionVSIXs
rm -rf ~/Library/"Application Support"/Code/Cache
rm -rf ~/Library/"Application Support"/Code/User/History
rm -rf ~/Library/"Application Support"/Code/logs
```

## Notion (desktop)

Data lives under `~/Library/Application Support/Notion` (often **not** in `Containers`).

| Item | Notes |
|------|--------|
| `notion.db` | **Do not delete** casually — local DB / offline; risk of resync and unsynced loss. |
| `Partitions/notion/Cache`, `Service Worker`, `Code Cache`, GPU/Dawn caches | Usually safe **with app quit**; first launch slower until rebuilt. |
| `Partitions/gdrive`, `meeting-notification`, `IndexedDB`, `File System` | Higher risk (auth / integration); avoid unless troubleshooting. |
| `Notion Mail`, `Notion Calendar` | Separate app folders; removing whole folder = reset client (re-login, redownload). |

## `~/Library/Caches` bulk cleanup

- **WeChat** data is usually under `~/Library/Containers/com.tencent.xinWeChat` — **do not** remove that for “cache cleanup.” In `Caches`, skip dirname matches for `tencent`, `wechat`, `xinwechat` (case-insensitive).
- **Quit heavy apps first** (e.g. Spotify) or their cache dirs may return “Operation not permitted.”
- Many `com.apple.*` entries are **EPERM** or SIP-protected — skip on failure; do not force.

```bash
CACHES="$HOME/Library/Caches"
for item in "$CACHES"/*; do
  [ -e "$item" ] || continue
  base=$(basename "$item")
  echo "$base" | grep -qiE 'tencent|wechat|xinwechat' && continue
  rm -rf "$item" || echo "skip: $base"
done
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
| `Caches/*` | App caches | ✅ Generally safe (see bulk section) |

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

If `UV_CACHE_DIR` points to an **external volume**, `du -sh` may be slow; size is optional.

### Set custom cache location (add to shell profile)
```bash
export UV_CACHE_DIR="/path/to/external/drive/.uv-cache"
```

## Cleanup Workflow

1. **Docker** → `docker system df` → `docker ps -a` → `docker image prune -a -f` and/or full `system prune` as needed
2. **Cursor / VS Code** → safe cache paths only (quit apps)
3. **`~/Library/Caches`** → optional bulk loop; exclude WeChat names; tolerate failures
4. **Scan Library** → `Application Support` / `Containers` / `Group Containers` tops
5. **App-specific** → Notion partitions, WeChat in-app, HA — case by case

## Safety Notes

- ❌ Never delete `*.vscdb` (only `.backup`)
- ❌ Never delete running Docker containers
- ❌ Never delete `com.apple.*` containers blindly
- ❌ Do not remove **Home Assistant** `Group Containers/*HAServer` if still in use
- ⚠️ Containers folder items need app uninstall to fully remove
- ✅ `Caches/` folder items are generally safe (with exclusions and EPERM expectations)
