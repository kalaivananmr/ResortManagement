// Installable customer app (Phase 8): the service worker serves the guest pages only.
if ('serviceWorker' in navigator && /^\/(book|my)\/?$/.test(window.location.pathname)) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => undefined))
}
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import './styles.css'
import { loadBrand } from './theme'

loadBrand()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
)
