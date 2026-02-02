refactor(frontend): typography refinement & market data integration

## Overview
Refined frontend UI components with improved typography consistency, integrated live market data into GlobalNav, and streamlined visual animations for a cleaner Swiss-style design aesthetic.

## Changes

### GlobalNav Component
- **Market Data Integration**: Added live market ticker display with NYT-style rotation
  - Rotates through indices, crypto, and FX rates every 5 seconds
  - Color-coded trend indicators (green for up, red for down)
  - Loading state handling for market data fetch
  - Tabular-nums font for consistent number alignment

- **Typography Refinement**: 
  - Updated color palette to zinc scale (zinc-900, zinc-500, zinc-400)
  - Font stack aligned with ChatPage (Inter Variable + system fallback)
  - Reduced font weights for date section (500/400 instead of 700/600)
  - Improved visual hierarchy with muted secondary text

- **Layout Adjustments**:
  - Increased height to 140px to accommodate two-row layout
  - Better spacing and alignment for market section
  - Removed navigation link underlines per design requirements

### ThinkingBlock Component
- **Removed TextShimmer**: Replaced animated shimmer effect with static text for cleaner, more professional appearance
- **Source Display Logic**: 
  - Prioritize `source_urls` (with clickable links) over `sources` (domain-only)
  - Prevent duplicate source display when both fields contain same domains
  - Added overflow count indicator (+N) when total sources exceed displayed items
  - Improved alignment with `items-center` for source badges

### WealthSidebar Component
- **Currency Display Fix**: Changed currency symbol from `$` to `HK$` for accurate financial representation
- Consistent currency formatting across asset breakdown sections

### SectionRenderer Component
- **Animation Cleanup**: Removed fade-in/slide-in animations for immediate content rendering
- Simplified rendering logic without animation delays

### ChatPage Component
- **Layout Integration**: Updated padding-top from 48px to 140px to accommodate taller GlobalNav
- **Market Data Flow**: Integrated market data and loading state into GlobalNav component
- Removed MarketIntelligenceStrip component (functionality consolidated into GlobalNav)

### Removed Components
- **text-shimmer.tsx**: Deleted unused shimmer animation component (57 lines removed)

## Technical Details
- Market ticker rotation uses stable ref-based counting to prevent index out-of-bounds
- Memoized ticker items array to prevent unnecessary re-renders
- Source overflow calculation uses `Math.max()` of both total fields for accuracy
- All color values standardized to Tailwind zinc palette for consistency

## Design Philosophy
Maintains Swiss International Typographic Style principles:
- Clean, purposeful whitespace
- Structured visual hierarchy
- Muted secondary information
- Emphasis on readability over decoration