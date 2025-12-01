import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { LandingPage, QuantPage } from './pages'

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/quant" element={<QuantPage />} />
      </Routes>
    </BrowserRouter>
  )
}

export default App
