import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './panel.css'
import { CopilotPanel } from './CopilotPanel'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <CopilotPanel />
  </StrictMode>,
)
