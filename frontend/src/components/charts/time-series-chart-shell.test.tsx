import { createRef, useEffect } from 'react'
import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { TimeSeriesChartInner, type TimeSeriesChartInnerProps } from './time-series-chart-shell'

describe('time-series chart visibility lifecycle', () => {
  it('keeps the rendered series mounted through hidden measurements and resizes on return', () => {
    const mounted = vi.fn()
    const unmounted = vi.fn()
    function SeriesProbe() {
      useEffect(() => {
        mounted()
        return () => { unmounted() }
      }, [])
      return <g data-testid="series-probe" />
    }
    const props: TimeSeriesChartInnerProps = {
      width: 640, height: 320,
      data: [{ date: new Date('2026-10-01'), balance: 100 }, { date: new Date('2026-10-02'), balance: 120 }],
      xDataKey: 'date', margin: { top: 20, right: 20, bottom: 20, left: 20 },
      animationDuration: 0, yDomainTween: false,
      containerRef: createRef<HTMLDivElement>(), lines: [{ dataKey: 'balance', stroke: '#879bc6' }],
      clipPathId: 'test-clip', children: <SeriesProbe />,
    }
    const view = render(<TimeSeriesChartInner {...props} />)
    const svg = view.container.querySelector('svg')
    expect(mounted).toHaveBeenCalledTimes(1)
    view.rerender(<TimeSeriesChartInner {...props} width={0} height={0} />)
    expect(view.container.querySelector('svg')).toBe(svg)
    expect(svg).toHaveAttribute('width', '640')
    expect(unmounted).not.toHaveBeenCalled()
    view.rerender(<TimeSeriesChartInner {...props} width={800} height={400} />)
    expect(view.container.querySelector('svg')).toBe(svg)
    expect(svg).toHaveAttribute('width', '800')
    expect(svg).toHaveAttribute('height', '400')
    expect(mounted).toHaveBeenCalledTimes(1)
  })

  it('waits for the first measurable size without constructing a zero-size plot', () => {
    const view = render(<TimeSeriesChartInner
      width={0} height={0} data={[]} xDataKey="date"
      margin={{ top: 20, right: 20, bottom: 20, left: 20 }}
      animationDuration={0} containerRef={createRef<HTMLDivElement>()}
      lines={[]} clipPathId="empty-clip"
    >{null}</TimeSeriesChartInner>)
    expect(view.container.querySelector('svg')).toBeNull()
  })
})

it('scopes the reveal clip to each chart instance', () => {
  const props: TimeSeriesChartInnerProps = {
    width: 640, height: 320,
    data: [{ date: new Date('2026-10-01'), balance: 100 }, { date: new Date('2026-10-02'), balance: 120 }],
    xDataKey: 'date', margin: { top: 20, right: 20, bottom: 20, left: 20 },
    animationDuration: 1100, containerRef: createRef<HTMLDivElement>(),
    lines: [{ dataKey: 'balance', stroke: '#879bc6' }], clipPathId: 'chart-area-grow-clip',
    children: <g />,
  }
  const view = render(<><TimeSeriesChartInner {...props} /><TimeSeriesChartInner {...props} /></>)
  const clips = [...view.container.querySelectorAll('clipPath')]
  expect(clips).toHaveLength(2)
  expect(new Set(clips.map(clip => clip.id)).size).toBe(2)
  for (const svg of view.container.querySelectorAll('svg')) {
    expect(svg.querySelector('[clip-path]')).toHaveAttribute('clip-path', `url(#${svg.querySelector('clipPath')?.id})`)
  }
})

it('retains SVG and series identity across ranges, data refreshes and hidden measurements', () => {
  const mounted = vi.fn()
  const unmounted = vi.fn()
  function Probe() {
    useEffect(() => { mounted(); return () => { unmounted() } }, [])
    return <g data-testid="persistent-series" />
  }
  const props: TimeSeriesChartInnerProps = {
    width: 640, height: 320,
    data: [{ date: new Date('2026-10-01'), balance: 100 }, { date: new Date('2026-10-02'), balance: 120 }],
    xDataKey: 'date', margin: { top: 20, right: 20, bottom: 20, left: 20 },
    animationDuration: 1100, containerRef: createRef<HTMLDivElement>(),
    lines: [{ dataKey: 'balance', stroke: '#879bc6' }], clipPathId: 'range-clip',
    children: <Probe />,
  }
  const view = render(<TimeSeriesChartInner {...props} revealSignature="30d" />)
  const svg = view.container.querySelector('svg')
  for (const range of ['mtd', 'last_month', 'ytd', '30d']) {
    view.rerender(<TimeSeriesChartInner {...props} revealSignature={range} data={props.data.map(p => ({ ...p, balance: 200 }))} />)
    expect(view.container.querySelector('svg')).toBe(svg)
  }
  view.rerender(<TimeSeriesChartInner {...props} revealSignature="30d" data={[]} />)
  view.rerender(<TimeSeriesChartInner {...props} revealSignature="30d" width={0} height={0} />)
  view.rerender(<TimeSeriesChartInner {...props} revealSignature="30d" />)
  expect(mounted).toHaveBeenCalledTimes(1)
  expect(unmounted).not.toHaveBeenCalled()
})
