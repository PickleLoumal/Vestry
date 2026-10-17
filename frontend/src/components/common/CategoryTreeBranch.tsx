import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

type CategoryTreeChildConnectorProps = {
  isLast?: boolean
  showEndMask?: boolean
  connectorClassName?: string
  maskClassName?: string
}

type CategoryTreeTableGroupRailProps = {
  children: ReactNode
  gridClassName: string
  showRail: boolean
  railClassName?: string
}

export function CategoryTreeTableGroupRail({
  children,
  gridClassName,
  showRail,
  railClassName,
}: CategoryTreeTableGroupRailProps) {
  return (
    <div className="relative" data-category-table-group>
      {showRail ? (
        <div
          aria-hidden
          className={cn('pointer-events-none absolute inset-0 z-[1] grid gap-2', gridClassName)}
        >
          <span className="relative">
            <span
              data-category-spine
              className={cn(
                'absolute left-[7.5px] top-[34px] bottom-8 w-px bg-border',
                railClassName
              )}
            />
          </span>
        </div>
      ) : null}
      {children}
    </div>
  )
}

type CategoryTreeMarkerProps = {
  color: string
  group?: boolean
  className?: string
}

export function CategoryTreeMarker({ color, group = false, className }: CategoryTreeMarkerProps) {
  if (!group) {
    return (
      <span
        aria-hidden
        data-category-marker="label"
        className={cn('size-2 shrink-0 rounded-full', className)}
        style={{ backgroundColor: color }}
      />
    )
  }

  return (
    <span
      aria-hidden
      data-category-marker="group"
      className={cn('grid size-3 shrink-0 rotate-45 grid-cols-2 place-items-center', className)}
    >
      {[0, 1, 2, 3].map((dot) => (
        <span key={dot} className="size-[3px] rounded-[1px]" style={{ backgroundColor: color }} />
      ))}
    </span>
  )
}

export function CategoryTreeChildConnector({
  isLast = false,
  showEndMask = true,
  connectorClassName,
  maskClassName,
}: CategoryTreeChildConnectorProps) {
  return (
    <>
      {isLast && showEndMask ? (
        <span
          aria-hidden
          data-category-spine-mask
          className={cn(
            'pointer-events-none absolute -left-4 top-1 bottom-0 z-[1] w-px bg-background',
            maskClassName
          )}
        />
      ) : null}
      <span
        aria-hidden
        data-category-connector
        className={cn(
          'pointer-events-none absolute -left-4 top-0 z-[2] h-2.5 w-2 rounded-bl-[6px] border-b border-l border-border',
          connectorClassName
        )}
      />
    </>
  )
}

type CategoryTreeChildrenRailProps = {
  children: ReactNode
  className?: string
  railClassName?: string
}

export function CategoryTreeChildrenRail({
  children,
  className,
  railClassName,
}: CategoryTreeChildrenRailProps) {
  return (
    <div data-category-children className={cn('relative mt-3 ml-2 min-w-0 pl-4', className)}>
      <span
        aria-hidden
        data-category-spine
        className={cn(
          'pointer-events-none absolute left-0 -top-2 bottom-0 w-px bg-border',
          railClassName
        )}
      />
      {children}
    </div>
  )
}

type CategoryTreeBranchProps<T> = {
  node: T
  getNodeId: (node: T) => string
  getChildren: (node: T) => T[]
  renderNode: (node: T, depth: number) => ReactNode
  depth?: number
  isLast?: boolean
  className?: string
  childrenClassName?: string
  childrenListClassName?: string
  childConnectorClassName?: string
}

export function CategoryTreeBranch<T>({
  node,
  getNodeId,
  getChildren,
  renderNode,
  depth = 0,
  isLast = false,
  className,
  childrenClassName,
  childrenListClassName,
  childConnectorClassName,
}: CategoryTreeBranchProps<T>) {
  const children = getChildren(node)

  return (
    <div
      role="treeitem"
      aria-level={depth + 1}
      data-category-node={getNodeId(node)}
      data-category-depth={depth}
      data-category-last={isLast || undefined}
      className={cn(depth === 0 ? 'min-w-0' : 'relative', className)}
    >
      {depth > 0 ? (
        <CategoryTreeChildConnector isLast={isLast} connectorClassName={childConnectorClassName} />
      ) : null}
      {renderNode(node, depth)}
      {children.length ? (
        <CategoryTreeChildrenRail className={childrenClassName}>
          <div className={cn('space-y-1.5', childrenListClassName)}>
            {children.map((child, index) => (
              <CategoryTreeBranch
                key={getNodeId(child)}
                node={child}
                getNodeId={getNodeId}
                getChildren={getChildren}
                renderNode={renderNode}
                depth={depth + 1}
                isLast={index === children.length - 1}
                className={className}
                childrenClassName={childrenClassName}
                childrenListClassName={childrenListClassName}
                childConnectorClassName={childConnectorClassName}
              />
            ))}
          </div>
        </CategoryTreeChildrenRail>
      ) : null}
    </div>
  )
}
