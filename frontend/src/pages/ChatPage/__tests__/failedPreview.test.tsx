import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ChatTranscriptStore } from '@/pages/ChatPage/chatTranscriptStore'
import { ChatWsClient } from '@/shared/api/ws'
import { StructuredStrategistRow } from '@/pages/ChatPage/StructuredStrategistRow'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'reader', timezone: 'UTC', capabilities: {} } }),
}))

it('canonical failure stops busy state while preserving the draft and explicit alert', () => {
  const store = new ChatTranscriptStore()
  const sid = 'audit-session'
  let seq=0
  const send = (method: string, params: unknown) => {
    const [frame] = ChatWsClient.parseHistoryNotifications([{ method, seq: ++seq, params }])
    if (frame.kind !== 'canonical') throw new Error('Expected a canonical chat notification')
    store.ingestCanonical(sid, frame.notification, frame.globalSeq)
  }
  const turn={id:'audit-run',items:[],itemsView:'full',status:'inProgress',error:null,startedAt:1,completedAt:null,durationMs:null}
  send('turn/started',{threadId:sid,turn})
  send('item/started',{threadId:sid,turnId:turn.id,startedAtMs:1000,item:{id:'draft',type:'agentMessage',phase:null,text:''}})
  send('item/agentMessage/delta',{threadId:sid,turnId:turn.id,itemId:'draft',delta:'Unverified retained draft.'})
  send('error',{threadId:sid,turnId:turn.id,willRetry:false,error:{code:'cancelled',message:'Run cancelled during binding'}})
  send('turn/completed',{threadId:sid,turn:{...turn,status:'failed',completedAt:2,durationMs:1000}})
  const msg=store.getSnapshot(sid).messages.find(m=>m.role==='strategist')!
  expect(msg.document).toBeNull()
  expect(msg.streamComplete).toBe(true)
  expect(msg.content).toBe('Unverified retained draft.')
  const {container}=render(<QueryClientProvider client={new QueryClient()}><StructuredStrategistRow msg={msg} /></QueryClientProvider>)
  expect(screen.getByRole('alert')).toHaveTextContent('Run cancelled during binding')
  const article=container.querySelector('[data-answer-source="preview"]')
  expect(article).toHaveTextContent('Unverified retained draft.')
  expect(article).not.toHaveAttribute('aria-busy')
  expect(container.querySelector('[data-answer-source="canonical"]')).toBeNull()
  store.clearAll()
})
