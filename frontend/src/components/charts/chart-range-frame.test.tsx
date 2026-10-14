import { createRef, useLayoutEffect } from 'react'
import { render } from '@testing-library/react'
import { expect, it } from 'vitest'
import { useChartStable, useYScale } from './chart-context'
import { TimeSeriesChartInner, type TimeSeriesChartInnerProps } from './time-series-chart-shell'

it('commits a new range with matching data and Y domain in every frame', () => {
  const frames: { date: string; max: number }[] = []
  function Probe() {
    const { data } = useChartStable()
    const yScale = useYScale()
    useLayoutEffect(() => {
      frames.push({ date: String(data[0]?.date), max: yScale.domain()[1]! })
    })
    return <g />
  }
  const props: TimeSeriesChartInnerProps = {
    width: 640, height: 320,
    data: [{ date: new Date('2026-09-01'), balance: 100 }, { date: new Date('2026-09-30'), balance: 120 }],
    xDataKey: 'date', margin: { top: 20, right: 20, bottom: 20, left: 20 },
    animationDuration: 1100, containerRef: createRef<HTMLDivElement>(),
    lines: [{ dataKey: 'balance', stroke: '#879bc6' }], clipPathId: 'frame-clip',
    children: <Probe />,
  }
  const view = render(<TimeSeriesChartInner {...props} revealSignature="September" />)
  frames.length = 0
  const next = [{ date: new Date('2026-10-01'), balance: 1000 }, { date: new Date('2026-10-14'), balance: 1200 }]
  view.rerender(<TimeSeriesChartInner {...props} data={next} revealSignature="October" xDomain={[next[0]!.date, next[1]!.date]} />)
  expect(frames.length).toBeGreaterThan(0)
  for (const frame of frames) {
    expect(frame.date).toBe(String(next[0]!.date))
    expect(frame.max).toBeGreaterThanOrEqual(1200)
  }
})
