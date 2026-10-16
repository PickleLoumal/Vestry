# Inbox interaction provenance

Reference investigation: `/Users/homemini/.codex/visualizations/2026/10/17/linear-inbox-motion/`.
The reference scripts were captured on October 12, 2026. Current Linear runtime
behavior was not measured. REA evidence summaries and original SHA-256/source
ranges are retained in that investigation directory.

## Applied contracts

- Inbox `readStateOnFirstSeen` separates group placement from current read state.
  `useNotificationGroups` captures membership for the current filter scope;
  refetch and pagination preserve existing IDs, new IDs use their current state,
  and new filter data/remount establishes a new snapshot. Placeholder data does
  not seed a new scope. Removed IDs are pruned.
- Notification row `nHt` and dot `oHt`: title stays primary while unread or
  selected. Nonselected read text uses 0.7 opacity in dark mode, 0.8 in light.
  Text transitions use 100ms opacity/font-weight ease-out and color
  cubic-bezier(0,.5,1,1). The transition remains installed on read rows so a
  React Query rerender cannot interrupt it; first paint has no transition.
- The 8px dot fades and scales to 0.4 while width, height and its 6px right margin
  shrink to zero. AnimatePresence skips initial animation. The source specifies
  no explicit Motion transition here; retain the project's Motion defaults,
  rather than assuming the title's 100ms also applies to the dot.
- `ReviewsHelper.Vt → Ft → Be → CollapseArrowIcon.f`: only the number's width and
  opacity spring, with title/count/arrow gap 5px and arrow inset -5px. Count
  content stays centered and overflow remains visible until exit completes.
  The wrapper stays mounted, permitting reversal without restarting the motion.
- The reference spring animates normalized 0/1 progress, then multiplies by
  measured content width. Its bundled react-spring engine integrates in 1ms
  steps, caps elapsed time at 64ms, uses mass 1, tension 2000, friction 100,
  precision .01 and default restVelocity .001. `notificationGroupSpring` keeps
  these numerical semantics without adding a second animation framework.
  Only DOM width/opacity are updated per frame; React renders at endpoints.
- The actual Inbox header overrides the generic arrow's 150ms transition to
  **100ms for opacity and transform**, CSS default ease. It uses the original
  16px triangle geometry, rotated 0° collapsed / 90° expanded.
- Group rows hide/show immediately. No full-list spring, stagger, or press-scale
  is added. Row backgrounds respond immediately; keyboard focus remains visible.
- Reduced motion completes dot/count changes immediately and disables CSS
  transitions. RAF callbacks and ResizeObservers are cleaned up on unmount.

## Vestry-specific integration

Read state remains owned by the existing notification mutation/cache. Failed
writes leave the unread dot intact. The selected row's last authoritative state
is retained in unread-only mode while its details are open; API refetch cannot
remove it midway through read feedback. Retention ends with deselection, removal,
view-scope change or unmount. Its position follows the API's occurred_at DESC,
id DESC ordering. Existing row keys and the scroll node remain stable.

Component/hook tests cover state, reduced motion, reversal and exit lifetimes. They do
not constitute browser-frame or installed-Electron visual acceptance.
