import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { LandingPage, QuantPage, ChatDemoPage } from './pages'

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/quant" element={<QuantPage />} />
        <Route path="/chat" element={<ChatDemoPage />} />
      </Routes>
    </BrowserRouter>
  )
}

export default App
