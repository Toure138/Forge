import { createRoot } from 'react-dom/client'
import '../index.css'
import { Demo } from './Demo'

// Without `StrictMode`: it renders everything twice, and the measures would count both.
createRoot(document.getElementById('root')!).render(<Demo />)
