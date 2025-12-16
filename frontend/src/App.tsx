import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { LandingPage, QuantPage, ChatDemoPage, ChatPage } from './pages'

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/quant" element={<QuantPage />} />
        <Route path="/chat-demo" element={<ChatDemoPage />} />
        <Route path="/chat" element={<ChatPage />} />
      </Routes>
    </BrowserRouter>
  )
}

export default App
